// Up to seven read-only descents of the same tree share one GPU submission
// with the active playout. Only the real SearchThread may expand nodes, consume
// search randomness, commit visits, or insert postprocessed values in NNCache.
#include "../search/searchnode.h"

struct NightyGoPrefetch {
  bool enabled = false;
  bool verified = false;
  bool rejected = false;
  uint64_t singles = 0, pairs = 0, quads = 0, octets = 0, hits = 0, discarded = 0;
  uint64_t verificationSingles = 0;
  int rows = 1, maxRows = 1, verifiedRows = 0;
  std::array<bool,9> checked{};
  static int width(int n) {
    return n >= 8 ? 8 : n >= 4 ? 4 : n >= 2 ? 2 : 1;
  }
  std::unique_ptr<SearchThread> scout;
  std::vector<std::unique_ptr<NNResultBuf>> pending;
  const ComputeHandle* handle = nullptr;

  void clearPosition() {
    discarded += pending.size();
    pending.clear();
    scout.reset();
  }

  static bool supported() {
    return gHandle && kgeBackendIsGpu() && rowsPerEval >= 2 &&
           !gWantFp16 && !NeuralNet::isUsingFP16(gHandle);
  }

  // Even the board hash is not enough: compare the exact tensors (including
  // ko, history, rules and komi) and all per-row backend options. Metadata
  // models are explicitly excluded below.
  static bool sameRow(const NNResultBuf& a, const NNResultBuf& b) {
    auto equal = [](const std::vector<float>& x, const std::vector<float>& y) {
      return x.size() == y.size() &&
             std::memcmp(x.data(), y.data(), x.size()*sizeof(float)) == 0;
    };
    return !a.hasRowMeta && !b.hasRowMeta && a.symmetry == b.symmetry &&
           a.policyOptimism == b.policyOptimism && a.includeOwnerMap == b.includeOwnerMap &&
           a.boardXSizeForServer == b.boardXSizeForServer && a.boardYSizeForServer == b.boardYSizeForServer &&
           equal(a.rowGlobalBuf, b.rowGlobalBuf) && equal(a.rowSpatialBuf, b.rowSpatialBuf);
  }

  auto find(const NNResultBuf& row) {
    return std::find_if(pending.begin(), pending.end(), [&](const auto& p){ return sameRow(*p, row); });
  }

  // At this point the real playout's virtual losses are already installed.
  // Reuse KataGo's own PUCT selection, never run a concurrent playout: its
  // backup could perturb the next selection and make a fixed budget diverge.
  bool predict(Search& search, const SearchThread& active, NNResultBuf& row) {
    auto& t = *scout;
    t.board = search.rootBoard;
    t.history = search.rootHistory;
    t.pla = search.rootPla;

    t.upperBoundVisitsLeft = active.upperBoundVisitsLeft;
    t.shouldCountPlayout = true;
    t.graphPath.clear();
    SearchNode* node = search.rootNode;
    for(int depth = 0; node && depth < 64; ++depth) {
      auto state = node->state.load(std::memory_order_acquire);
      if(state < SearchNode::STATE_EXPANDED0 || !t.graphPath.insert(node).second ||
         t.pla != node->nextPla || t.history.isGameFinished) return false;
      int count, index;
      Loc loc;
      bool countVisit;
      search.selectBestChildToDescend(t, *node, state, count, index, loc, countVisit, depth == 0);
      if(index < 0 || !countVisit || !t.history.isLegal(t.board, loc, t.pla)) return false;
      t.history.makeBoardMoveAssumeLegal(t.board, loc, t.pla, search.rootKoHashTable);
      t.pla = getOpp(t.pla);
      if(index == count) {
        // Local edge reservations and virtual losses diversify the following
        // scouts. Never increment a SearchNode counter, even temporarily.
        t.predictedEdges.emplace_back(node, loc);
        t.predictedPath.insert(t.graphPath.begin(), t.graphPath.end());
        if(t.history.isGameFinished) return false;
        const auto& p = search.searchParams;
        MiscNNInputParams input;
        input.drawEquivalentWinsForWhite = p.drawEquivalentWinsForWhite;
        input.enablePassingHacks = p.enablePassingHacks;
        input.nnPolicyTemperature = p.nnPolicyTemperature;
        input.avoidMYTDaggerHack = p.avoidMYTDaggerHackPla == t.pla;
        input.policyOptimism = p.policyOptimism;
        if(p.ignoreAllHistory) input.maxHistory = 0;
        else if(p.ignorePreRootHistory) input.maxHistory = depth + 1;
        row.includeOwnerMap = true;
        row.boardXSizeForServer = t.board.x_size;
        row.boardYSizeForServer = t.board.y_size;
        row.symmetry = search.nnEvaluator->getDefaultSymmetry();
        row.policyOptimism = p.policyOptimism;
        search.nnEvaluator->fillRowBufs(t.board, t.history, t.pla, nullptr, input, row);
        return true;
      }
      node = node->getChildren(state)[index].getIfAllocated();
    }
    return false;
  }

  using Buffer = std::unique_ptr<NNResultBuf>;
  int collect(Search& search, const SearchThread& active, NNResultBuf& buf,
              std::array<Buffer,7>& guesses) {
    if(!scout) scout = std::make_unique<SearchThread>(0, search);
    scout->rand.copyForPrediction(active.rand);
    scout->predictedEdges.clear();
    scout->predictedPath.clear();
    int n = 0;
    // Stop on a narrow, terminal or duplicate frontier. Never pad a batch
    // with copies of the same position or count speculative work as visits.
    const int attempts = rows == 2 ? 1 : rows*2;
    for(int i=0; i < attempts && n < rows-1; ++i) {
      auto guess = std::make_unique<NNResultBuf>();
      if(!predict(search, active, *guess) || sameRow(buf, *guess) || find(*guess) != pending.end())
        continue;
      bool duplicate = false;
      for(int j=0; j<n; ++j) duplicate |= sameRow(*guesses[j], *guess);
      if(!duplicate) guesses[n++] = std::move(guess);
    }
    return width(n+1);
  }

  static std::shared_ptr<NNOutput> outputFor(const NNResultBuf& buf) {
    auto out = std::make_shared<NNOutput>();
    out->nnXLen = gXLen;
    out->nnYLen = gYLen;
    if(buf.includeOwnerMap) out->whiteOwnerMap = new float[gXLen*gYLen];
    return out;
  }

  void single(NNResultBuf& buf) {
    auto out = outputFor(buf);
    NNResultBuf* input = &buf;
    std::vector<NNOutput*> outputs{out.get()};
    NeuralNet::getOutput(gHandle, gInputs, 1, &input, outputs);
    ++singles;
    validateOutput(*out);
    buf.result = std::move(out);
    buf.hasResult = true;
  }

  static std::array<float,9> heads(const NNOutput& x) {
    return {x.whiteWinProb,x.whiteLossProb,x.whiteNoResultProb,x.whiteScoreMean,
        x.whiteScoreMeanSq,x.whiteLead,x.varTimeLeft,x.shorttermWinlossError,x.shorttermScoreError};
  }

  static void validateRow(const NNOutput& result) {
    validateOutput(result);
    for(const auto v : heads(result))
      if(!std::isfinite(v)) throw std::runtime_error("Invalid batch value head");
    if(!result.whiteOwnerMap) throw std::runtime_error("Missing batch ownership");
    for(int i=0; i < gXLen*gYLen; ++i)
      if(!std::isfinite(result.whiteOwnerMap[i])) throw std::runtime_error("Invalid batch ownership");
  }

  static bool identical(const NNOutput& a, const NNOutput& b) {
    const auto x = heads(a), y = heads(b);
    const int hw = gXLen*gYLen;
    return std::memcmp(x.data(), y.data(), x.size()*sizeof(float)) == 0 &&
      std::memcmp(a.policyProbs,b.policyProbs,(hw+1)*sizeof(float)) == 0 &&
      std::memcmp(a.whiteOwnerMap,b.whiteOwnerMap,hw*sizeof(float)) == 0;
  }

  void reject() {
    clearPosition();
    enabled = false;
    rejected = true;
    rows = 1;
  }

  void forward(NNResultBuf& buf, Search* search, SearchThread* active) {
    if(enabled && (handle != gHandle || !supported())) reject();
    // Publish the first candidate before paying the per-width
    // verification cost. Don't guess during beginSearch or at tiny budgets.
    if(!enabled || !search || !active || search->getRootVisits() < 4 ||
       buf.hasRowMeta || !buf.includeOwnerMap)
      return single(buf);
    auto cached = find(buf);
    if(cached != pending.end()) {
      // NNEvaluator normalizes this exact output in place. Never share it.
      buf.result = std::move((*cached)->result);
      pending.erase(cached);
      buf.hasResult = true;
      ++hits;
      return;
    }
    std::array<Buffer,7> guesses;
    int count;
    try {
      count = collect(*search, *active, buf, guesses);
    } catch(const std::exception&) {
      reject();
      return single(buf);
    }
    if(count == 1) return single(buf);

    std::array<NNResultBuf*,8> inputs{&buf};
    std::array<std::shared_ptr<NNOutput>,8> batch;
    try {
      std::vector<NNOutput*> outputs;
      for(int i=0; i<count; ++i) {
        if(i) inputs[i] = guesses[i-1].get();
        batch[i] = outputFor(*inputs[i]);
        outputs.push_back(batch[i].get());
      }
      NeuralNet::getOutput(gHandle, gInputs, count, inputs.data(), outputs);
      if(count == 2) ++pairs;
      else if(count == 4) ++quads;
      else ++octets;
      for(int i=0; i<count; ++i) validateRow(*batch[i]);

      // Verify every slot on the first dispatch of EACH width. Never allow a
      // working B2 to vouch for B4 or B8. Compare every output bit, including
      // all ownership values, pass logit and uncertainty heads.
      if(!checked[count]) {
        for(int i=0; i<count; ++i) {
          single(*inputs[i]);
          ++verificationSingles;
          if(!identical(*batch[i], *inputs[i]->result)) {
            discarded += count-1;
            return reject(); // buf already holds the verified serial output.
          }
        }
        checked[count] = verified = true;
        verifiedRows = std::max(verifiedRows, count);
      }
      for(int i=1; i<count; ++i) {
        guesses[i-1]->result = std::move(batch[i]);
        if(pending.size() >= 16u + 4u*(maxRows-2)) {
          pending.erase(pending.begin());
          ++discarded;
        }
        pending.push_back(std::move(guesses[i-1]));
      }
    } catch(const std::exception&) {
      reject();
      return single(buf);
    }
    buf.result = std::move(batch[0]);
    buf.hasResult = true;
  }
};

static NightyGoPrefetch treePrefetch;

extern "C" KATAEVAL_EXPORT int kgeSetTreePrefetch(int mode) {
  treePrefetch = NightyGoPrefetch{};
  auto& p = treePrefetch;
  p.handle = gHandle;
  // Preserve the original 0 / 1 ABI. Positive widths are ceilings, not
  // permission to exceed the device/model-specific memory and dispatch caps.
  if((mode == 1 || mode == 2 || mode == 4 || mode == 8) && p.supported()) {
    p.enabled = true;
    p.maxRows = p.rows = p.width(std::min(mode == 1 ? 2 : mode, rowsPerEval));
  }
  return p.enabled ? 1 : 0;
}

extern "C" KATAEVAL_EXPORT const char* kgeTreePrefetchStats() {
  static std::string json;
  const auto& p = treePrefetch;
  json = nlohmann::json{{"enabled",p.enabled},{"verified",p.verified},{"rejected",p.rejected},
    {"rows",p.rows},{"maxRows",p.maxRows},{"verifiedRows",p.verifiedRows},
    {"verificationSingles",p.verificationSingles},{"quads",p.quads},{"octets",p.octets},
    {"singles",p.singles},{"pairs",p.pairs},{"hits",p.hits},{"pending",p.pending.size()},
    {"discarded",p.discarded}}.dump();
  return json.c_str();
}

// A second read-only path down the same KataGo tree shares one GPU dispatch
// with the active playout. Only the real SearchThread may expand nodes, consume
// search randomness, commit visits, or insert postprocessed values in NNCache.
#include "../search/searchnode.h"

struct NightyGoPrefetch {
  bool enabled = false;
  bool verified = false;
  bool rejected = false;
  uint64_t singles = 0, pairs = 0, hits = 0, discarded = 0;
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
    if(!scout) scout = std::make_unique<SearchThread>(0, search);
    auto& t = *scout;
    t.board = search.rootBoard;
    t.history = search.rootHistory;
    t.pla = search.rootPla;
    t.rand.copyForPrediction(active.rand);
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

  static bool identical(const NNOutput& a, const NNOutput& b) {
    auto heads = [](const NNOutput& x) {
      return std::array<float,9>{x.whiteWinProb,x.whiteLossProb,x.whiteNoResultProb,x.whiteScoreMean,
        x.whiteScoreMeanSq,x.whiteLead,x.varTimeLeft,x.shorttermWinlossError,x.shorttermScoreError};
    };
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
  }

  void forward(NNResultBuf& buf, Search* search, SearchThread* active) {
    if(enabled && (handle != gHandle || !supported())) reject();
    // Publish the first candidate before paying the one-time dual-row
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
    auto next = std::make_unique<NNResultBuf>();
    bool found = false;
    try {
      found = predict(*search, *active, *next);
    } catch(const std::exception&) {
      // An unexpected scout path must not invalidate a real playout.
      reject();
      return single(buf);
    }
    if(!found || sameRow(buf, *next) || find(*next) != pending.end())
      return single(buf);

    auto required = outputFor(buf);
    auto predicted = outputFor(*next);
    NNResultBuf* rows[] = {&buf, next.get()};
    std::vector<NNOutput*> outputs{required.get(), predicted.get()};
    try {
      NeuralNet::getOutput(gHandle, gInputs, 2, rows, outputs);
      ++pairs;
      validateOutput(*required);
      validateOutput(*predicted);
    } catch(const std::exception&) {
      reject();
      return single(buf);
    }
    // On the first pair verify both slots against single-row execution, in
    // full, before either result is used. No tolerance or score-only checks.
    if(!verified) {
      single(buf);
      single(*next);
      if(!identical(*required, *buf.result) || !identical(*predicted, *next->result)) {
        ++discarded;
        return reject();
      }
      verified = true;
    }
    buf.result = std::move(required);
    buf.hasResult = true;
    next->result = std::move(predicted);
    if(pending.size() == 16) {
      pending.erase(pending.begin());
      ++discarded;
    }
    pending.push_back(std::move(next));
  }
};

static NightyGoPrefetch treePrefetch;

extern "C" KATAEVAL_EXPORT int kgeSetTreePrefetch(int enabled) {
  treePrefetch = NightyGoPrefetch{};
  treePrefetch.handle = gHandle;
  treePrefetch.enabled = enabled && NightyGoPrefetch::supported();
  return treePrefetch.enabled ? 1 : 0;
}

extern "C" KATAEVAL_EXPORT const char* kgeTreePrefetchStats() {
  static std::string json;
  const auto& p = treePrefetch;
  json = nlohmann::json{{"enabled",p.enabled},{"verified",p.verified},{"rejected",p.rejected},
    {"singles",p.singles},{"pairs",p.pairs},{"hits",p.hits},{"pending",p.pending.size()},
    {"discarded",p.discarded}}.dump();
  return json.c_str();
}

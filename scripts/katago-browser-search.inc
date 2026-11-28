// Persistent, single-worker PUCT. Each call runs a bounded batch of leaves,
// then JS can service stop messages without pthreads or shared-array buffers.
namespace {
using Tree = std::unique_ptr<SNode, decltype(&freeTree)>;
Tree liveTree(nullptr, freeTree);
int visitsSinceTrim = 0;
constexpr int ANY_MOVE = -2;

int moveIndex(const SNode& node, int move) {
  const auto found = std::find(node.childMoves.begin(), node.childMoves.end(), move);
  return found == node.childMoves.end() ? -1 : static_cast<int>(found - node.childMoves.begin());
}

Tree takeContinuation(const RecordPosition& before, const RecordPosition& after) {
  Tree result(nullptr, freeTree);
  if(!liveTree || before.history.rules != after.history.rules || before.handicap != after.handicap ||
     before.events.size() >= after.events.size() ||
     !std::equal(before.events.begin(), before.events.end(), after.events.begin())) return result;
  SNode* node = liveTree.get();
  SNode** child = nullptr;
  Player player = before.history.presumedNextMovePla;
  for(size_t i = before.events.size(); i < after.events.size(); i++) {
    const auto [op, move] = after.events[i];
    if(op != player) return result;  // Edits, PL or out-of-turn moves change the search context.
    int index = moveIndex(*node, move);
    if(index < 0 || !node->children[index]) return result;
    child = &node->children[index];
    node = *child;
    player = getOpp(player);
  }
  if(child && player == after.history.presumedNextMovePla) {
    result.reset(*child);
    *child = nullptr;
  }
  return result;
}

int mostVisited(const SNode& node) {
  int index = -1, visits = 0;
  for(size_t i = 0; i < node.children.size(); i++) {
    if(node.children[i] && node.children[i]->visits > visits) {
      index = static_cast<int>(i);
      visits = node.children[i]->visits;
    }
  }
  return index;
}

size_t trimTree(SNode* node, int depth, int cutoff) {
  size_t kept = 1;
  for(SNode*& child: node->children) {
    if(!child) continue;
    if(depth >= 2 && child->visits <= cutoff) {
      freeTree(child);
      child = nullptr;
    } else kept += trimTree(child, depth + 1, cutoff);
  }
  return kept;
}
}  // namespace

static void recordPositionChanged(const RecordPosition* before, const RecordPosition& after) {
  liveTree = before ? takeContinuation(*before, after) : Tree(nullptr, freeTree);
  visitsSinceTrim = 0;
}

// Reused by one-shot upstream PUCT and by retained search. Virtual loss spreads
// a neural batch across leaves. A terminal node backs up its actual result.
static int advancePuct(SNode* root, const Board& rootBoard, const BoardHistory& rootHist,
                       Player rootPla, int forceIndex, int maxVisits, double maxTimeMs,
                       int topK, double exploration, float* policies, float* values) {
  const int hw = gXLen * gYLen;
  const auto start = std::chrono::steady_clock::now();
  int done = 0;
  while(done < maxVisits) {
    const int batch = std::min(KGE_MAX_BATCH, maxVisits - done);
    std::vector<Board> boards;
    std::vector<BoardHistory> histories;
    std::vector<Player> players;
    std::vector<std::vector<SNode*>> paths;
    boards.reserve(batch); histories.reserve(batch);
    auto backup = [](const std::vector<SNode*>& path, double utility) {
      for(SNode* n: path) { n->valueSumWhite += utility; n->visits++; n->virtualLoss--; }
    };
    for(int b = 0; b < batch; b++) {
      Board board = rootBoard;
      BoardHistory hist = rootHist;
      Player player = rootPla;
      SNode* node = root;
      std::vector<SNode*> path{node};
      node->virtualLoss++;
      while(node->expanded && !hist.isGameFinished) {
        int index = node == root && forceIndex >= 0 ? forceIndex : selectChildPUCT(node, player, exploration);
        if(index < 0) break;
        hist.makeBoardMoveAssumeLegal(board, recordLoc(node->childMoves[index],true), player, nullptr);
        player = getOpp(player);
        if(!node->children[index]) node->children[index] = new SNode();
        node = node->children[index];
        node->virtualLoss++;
        path.push_back(node);
      }
      if(hist.isGameFinished) {
        backup(path, hist.winner == P_WHITE ? 1.0 : hist.winner == P_BLACK ? -1.0 : 0.0);
      } else {
        boards.push_back(std::move(board));
        histories.push_back(std::move(hist));
        players.push_back(player);
        paths.push_back(std::move(path));
      }
    }
    const int count = static_cast<int>(boards.size());
    if(count > 0) {
      std::vector<const Board*> bp;
      std::vector<const BoardHistory*> hp;
      for(int i = 0; i < count; i++) { bp.push_back(&boards[i]); hp.push_back(&histories[i]); }
      evalBatch(bp, hp, players, policies, values);
      for(int i = 0; i < count; i++) {
        SNode* leaf = paths[i].back();
        if(!leaf->expanded)
          expandNode(leaf, policies + i*(hw+1), boards[i], histories[i], players[i], topK);
        backup(paths[i], whiteUtil(values[i*5], values[i*5+1], values[i*5+2]));
      }
    }
    done += batch;
    if(std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now() - start).count() >= maxTimeMs)
      break;
  }
  return done;
}

extern "C" KATAEVAL_EXPORT int kgeSearchStep(int move, int visits, double maxTimeMs, int* visitsOut,
                                             float* winrateOut, int* pvOut, int pvCap, int* pvLenOut) {
  try {
    if(!recordPosition || visits < 0 || pvCap < 1) throw std::runtime_error("Invalid analysis request");
    if(!liveTree) liveTree.reset(new SNode());
    auto& board = recordPosition->board;
    auto& hist = recordPosition->history;
    Player player = hist.presumedNextMovePla;
    if(hist.isGameFinished) throw std::runtime_error("The game is finished");
    const int hw = gXLen * gYLen, topK = 32;
    std::vector<float> policies(KGE_MAX_BATCH*(hw+1)), values(KGE_MAX_BATCH*5);
    if(!liveTree->expanded) {
      std::vector<const Board*> bp{&board};
      std::vector<const BoardHistory*> hp{&hist};
      std::vector<Player> players{player};
      evalBatch(bp, hp, players, policies.data(), values.data());
      expandNode(liveTree.get(), policies.data(), board, hist, player, topK);
    }
    int index = -1;
    if(move != ANY_MOVE) {
      if(!hist.isLegal(board, recordLoc(move,true), player)) throw std::runtime_error("Illegal search candidate");
      index = moveIndex(*liveTree, move);
      if(index < 0) {
        index = static_cast<int>(liveTree->children.size());
        liveTree->childMoves.push_back(move);
        liveTree->childPriors.push_back(0);
        liveTree->children.push_back(nullptr);
      }
    }
    visitsSinceTrim += advancePuct(liveTree.get(), board, hist, player, index, visits, maxTimeMs,
                                   topK, 1.1, policies.data(), values.data());
    // Limit materialized nodes during hours of pondering. Root and candidate
    // statistics stay cumulative; occasionally discard the least visited deep branches.
    if(visitsSinceTrim >= 16384) {
      size_t size = trimTree(liveTree.get(), 0, 0);
      for(int cutoff = 1; size > 65536; cutoff *= 2) size = trimTree(liveTree.get(), 0, cutoff);
      visitsSinceTrim = 0;
    }
    const SNode* node = index < 0 ? liveTree.get() : liveTree->children[index];
    const auto report = [player](const SNode* n, int& count, float& winrate) {
      count = n ? n->visits : 0;
      const double utility = count ? n->valueSumWhite / count : 0.0;
      winrate = static_cast<float>((1.0 + (player == P_WHITE ? utility : -utility)) * 0.5);
    };
    report(node, visitsOut[0], winrateOut[0]);
    report(liveTree.get(), visitsOut[1], winrateOut[1]);
    int length = 0;
    if(index >= 0 && node) pvOut[length++] = move;
    while(node && length < pvCap) {
      int best = mostVisited(*node);
      if(best < 0) break;
      pvOut[length++] = node->childMoves[best];
      node = node->children[best];
    }
    *pvLenOut = length;
    return 1;
  } catch(const std::exception& e) {
    liveTree.reset();  // A failed inference can leave virtual losses on an unfinished batch.
    gErr = e.what();
    return 0;
  }
}

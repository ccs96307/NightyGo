// The upstream analysis engine running cooperatively inside a single Web Worker.
// Only the NN submission and search-loop scheduling differ from KataGo's CLI.
#include "../program/setup.h"

#ifdef __EMSCRIPTEN__
#include <compat/malloc.h>
#include <emscripten/heap.h>

// Linear memory never shrinks after a large model is unpacked. Measure
// allocated blocks, not HEAPU8.length. Leave room for a final snapshot,
// reclaiming the old root and the next evaluation.
extern "C" KATAEVAL_EXPORT int kgeKataMemoryLow() {
  const size_t ceiling = emscripten_get_heap_max();
  return ceiling > 0 && mallinfo().uordblks >= ceiling - ceiling/5;
}
#endif

LoadedModel* nightygoLoadedModel() { return gModel; }

#include "nightygo-prefetch.inc"

namespace {
std::unique_ptr<NNEvaluator> kataEval;
std::unique_ptr<Search> kataSearch;
std::unique_ptr<SearchThread> kataThread;
std::string kataJson;

}  // namespace

void nightygoForward(NNResultBuf& buf) {
  treePrefetch.forward(buf, kataSearch.get(), kataThread.get());
}

namespace {
void initKataSearch() {
  if(kataSearch) return;
  if(!recordPosition || !gHandle) throw std::runtime_error("No model or SGF position selected");

  // Match KataGo analysis with forDeterministicTesting=true, one analysis/search
  // thread, nnForcedSymmetry=0, and KaTrain's default wideRootNoise=0.04.
  Rand seedRand("forDeterministicTesting");
  std::string nnSeed = Global::uint64ToString(seedRand.nextUInt64());
  std::string first = Global::uint64ToHexString(seedRand.nextUInt64());
  // The native GCC build evaluates the right operand of its seed concatenation first.
  std::string second = Global::uint64ToHexString(seedRand.nextUInt64());
  static Logger log(nullptr, false, false, false, false);
  ConfigParser cfg(std::map<std::string,std::string>{
    {"numSearchThreads","1"}, {"conservativePass","true"}
  });
  kataEval = std::make_unique<NNEvaluator>("KataGo", gModelPath, "", &log, 1,
    gXLen, gYLen, true, gUseNHWC, 13, 8, false, "", enabled_t::False,
    1, std::vector<int>{-1}, nnSeed, false, 0, true, cfg);
  auto params = Setup::loadSingleParams(cfg, Setup::SETUP_FOR_ANALYSIS, false);
  kataSearch = std::make_unique<Search>(params, kataEval.get(), &log, second + first);
  kataSearch->setPosition(recordPosition->history.presumedNextMovePla, recordPosition->board, recordPosition->history);
  kataSearch->setAlwaysIncludeOwnerMap(true);
}

void updateKataPosition(const RecordPosition* before, const RecordPosition& after) {
  if(!kataSearch) return;
  treePrefetch.clearPosition();
  // SearchThread holds the old root's board, history, graph path and RNG.
  kataThread.reset();
  if(before && before->history.rules == after.history.rules && before->handicap == after.handicap &&
     before->events.size() < after.events.size() &&
     std::equal(before->events.begin(), before->events.end(), after.events.begin())) {
    bool advanced = true;
    for(size_t i = before->events.size(); i < after.events.size(); i++) {
      const auto [op, move] = after.events[i];
      if(op != kataSearch->getRootPla() || !kataSearch->makeMove(recordLoc(move,true), op)) {
        advanced = false;
        break;
      }
    }
    if(advanced && kataSearch->getRootPla() == after.history.presumedNextMovePla) return;
  }
  kataSearch->setPosition(after.history.presumedNextMovePla, after.board, after.history);
}
}

extern "C" KATAEVAL_EXPORT int kgeKataStep(int additionalVisits) {
  try {
    if(additionalVisits < 0) throw std::runtime_error("Negative search visit count");
    initKataSearch();
    if(!kataThread) {
      kataSearch->beginSearch(false);
      kataThread = std::make_unique<SearchThread>(0, *kataSearch);
    }
    // No futile-visit pruning or artificial deadline at a browser yield point.
    // Keep the SearchThread, including the RNG, alive across every step.
    for(int i = 0; i < additionalVisits; ) {
      if(kataSearch->runSinglePlayout(*kataThread, 1e30)) i++;
    }
    return static_cast<int>(kataSearch->getRootVisits());
  } catch(const std::exception& e) {
    gErr = e.what();
    treePrefetch.clearPosition();
    kataThread.reset();
    kataSearch.reset();
    return -1;
  }
}

extern "C" KATAEVAL_EXPORT const char* kgeKataSnapshot() {
  try {
    nlohmann::json result;
    if(!kataSearch || !kataSearch->getAnalysisJson(C_EMPTY, 15, true, false, true,
                                                   false, false, false, false, false, result))
      throw std::runtime_error("No searched KataGo position");
    kataJson = result.dump();
    return kataJson.c_str();
  } catch(const std::exception& e) {
    gErr = e.what();
    return nullptr;
  }
}

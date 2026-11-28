// SGF replay for the single-thread browser engine. Included in kataeval.cpp so
// eval, AI play and continuous MCTS all use the same Board and BoardHistory.
#include <memory>

namespace {
using RecordEvent = std::pair<int,int>;  // opcode, row-major location or player
enum RecordOp { NEXT_PLAYER, MOVE_BLACK, MOVE_WHITE, CLEAR_STONE, SET_BLACK, SET_WHITE, END_SETUP };

struct RecordPosition {
  Board board;
  BoardHistory history;
  std::vector<RecordEvent> events;
  RecordPosition(double komi): board(gXLen, gYLen) {
    Rules rules = Rules::getTrompTaylorish();
    rules.multiStoneSuicideLegal = false;
    rules.komi = static_cast<float>(komi);
    history.clear(board, P_BLACK, rules, 0);
  }
};
std::unique_ptr<RecordPosition> recordPosition;

Loc recordLoc(int loc, bool allowPass) {
  if(loc == -1 && allowPass) return Board::PASS_LOC;
  if(loc < 0 || loc >= gXLen*gYLen) throw std::runtime_error("SGF point is outside the board");
  return Location::getLoc(loc % gXLen, loc / gXLen, gXLen);
}

void recordPlayer(RecordPosition& pos, int player) {
  if(player != P_BLACK && player != P_WHITE) throw std::runtime_error("Invalid SGF player");
  auto& hist = pos.history;
  if(player == hist.presumedNextMovePla) return;
  // PL changes whose move it is without playing a pass or erasing ko history.
  // These rules use positional superko, so previous keys are board hashes.
  hist.presumedNextMovePla = player;
  pos.board.ko_loc = Board::NULL_LOC;
  for(int y = 0; y < gYLen; y++) for(int x = 0; x < gXLen; x++) {
    Loc loc = Location::getLoc(x,y,gXLen);
    hist.superKoBanned[loc] = pos.board.isLegalIgnoringKo(loc, player, false) &&
      hist.numberOfKoHashOccurrencesInHistory(pos.board.getPosHashAfterMove(loc, player), nullptr) > 0;
  }
}

void replayRecord(RecordPosition& pos, const std::vector<RecordEvent>& events) {
  std::vector<Move> placements;
  for(const auto& [op, value]: events) {
    if(op >= CLEAR_STONE && op <= SET_WHITE) {
      placements.emplace_back(recordLoc(value,false), op - CLEAR_STONE);
    } else if(op == END_SETUP) {
      // Apply an SGF setup node simultaneously. Sequential placements would
      // capture neighbouring stones while building perfectly valid diagrams.
      if(pos.board.setStonesTolerant(placements) != 0)
        throw std::runtime_error("KataGo cannot analyze a setup containing a chain with no liberties");
      placements.clear();
      const Rules rules = pos.history.rules;
      const Player player = pos.history.presumedNextMovePla;
      pos.history.clear(pos.board, player, rules, 0);
    } else if(op == NEXT_PLAYER) {
      recordPlayer(pos, value);
    } else if(op == MOVE_BLACK || op == MOVE_WHITE) {
      recordPlayer(pos, op);
      Loc loc = recordLoc(value,true);
      // SGF can record moves played under other ko rules. Honor the record,
      // then enforce full positional superko when choosing future moves.
      if(!pos.board.isLegalIgnoringKo(loc,op,false))
        throw std::runtime_error("Illegal move in SGF position");
      pos.history.makeBoardMoveAssumeLegal(pos.board, loc, op, nullptr);
    } else {
      throw std::runtime_error("Invalid SGF position event");
    }
  }
  if(!placements.empty()) throw std::runtime_error("Incomplete SGF setup node");
}
}  // namespace

static void recordPositionChanged(const RecordPosition* before, const RecordPosition& after);

static void copyRecordPosition(Board& board, BoardHistory& hist) {
  if(!recordPosition) throw std::runtime_error("No SGF position selected");
  board = recordPosition->board;
  hist = recordPosition->history;
}

extern "C" KATAEVAL_EXPORT int kgeSetPosition(const int* locations, const int* ops, int count, int toPlay, double komi) {
  if(!gHandle) { gErr = "No model loaded"; return 0; }
  try {
    if(count < 0 || !std::isfinite(komi)) throw std::runtime_error("Invalid SGF position");
    std::vector<RecordEvent> events;
    events.reserve(count);
    for(int i = 0; i < count; i++) events.emplace_back(ops[i], locations[i]);
    if(recordPosition && recordPosition->history.rules.komi == static_cast<float>(komi) &&
       recordPosition->history.presumedNextMovePla == toPlay && recordPosition->events == events) return 1;
    auto next = std::make_unique<RecordPosition>(komi);
    replayRecord(*next, events);
    recordPlayer(*next, toPlay);
    next->events = std::move(events);
    recordPositionChanged(recordPosition.get(), *next);
    recordPosition = std::move(next);
    return 1;
  } catch(const std::exception& e) {
    gErr = e.what();
    return 0;
  }
}

#include "nightygo-search.inc"

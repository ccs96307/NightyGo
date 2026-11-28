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
  int handicap;
  RecordPosition(const Rules& rules, int handicap_): board(gXLen, gYLen), handicap(handicap_) {
    history.clear(board, P_BLACK, rules, 0);
    history.setOverrideNumHandicapStones(handicap);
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
  // PL sets the mover without manufacturing a pass or deleting older positions.
  const Rules rules = hist.rules;
  pos.board.ko_loc = Board::NULL_LOC;
  if(hist.moveHistory.empty()) {
    hist.clear(pos.board, player, rules, 0);
    hist.setOverrideNumHandicapStones(pos.handicap);
    return;
  }
  const Player before = hist.presumedNextMovePla;
  hist.presumedNextMovePla = player;
  hist.recentBoards[hist.currentRecentBoardIdx].ko_loc = Board::NULL_LOC;
  if(rules.koRule == Rules::KO_SITUATIONAL || rules.koRule == Rules::KO_SIMPLE || hist.encorePhase > 0) {
    // Replace only the current situation's player in KataGo's history hash.
    // Under positional superko the hash does not include the player.
    hist.koHashHistory.back() ^= Board::ZOBRIST_PLAYER_HASH[before] ^ Board::ZOBRIST_PLAYER_HASH[player];
  }
  std::fill(hist.superKoBanned, hist.superKoBanned + Board::MAX_ARR_SIZE, false);
  if(hist.encorePhase > 0) {
    for(const auto& capture: hist.koCapturesInEncore)
      if(capture.posHashBeforeMove == pos.board.pos_hash && capture.movePla == player)
        hist.superKoBanned[capture.moveLoc] = true;
  } else if(rules.koRule != Rules::KO_SIMPLE) {
    for(int y = 0; y < gYLen; y++) for(int x = 0; x < gXLen; x++) {
      Loc loc = Location::getLoc(x,y,gXLen);
      if(!pos.board.isLegalIgnoringKo(loc, player, rules.multiStoneSuicideLegal)) continue;
      Hash128 hash = pos.board.getPosHashAfterMove(loc, player);
      if(rules.koRule == Rules::KO_SITUATIONAL) hash ^= Board::ZOBRIST_PLAYER_HASH[getOpp(player)];
      hist.superKoBanned[loc] = hist.numberOfKoHashOccurrencesInHistory(hash, nullptr) > 0;
    }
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
      pos.history.setOverrideNumHandicapStones(pos.handicap);
    } else if(op == NEXT_PLAYER) {
      recordPlayer(pos, value);
    } else if(op == MOVE_BLACK || op == MOVE_WHITE) {
      recordPlayer(pos, op);
      Loc loc = recordLoc(value,true);
      // SGF can record moves played under other ko rules. Honor the record,
      // then enforce the selected rules when choosing future moves.
      if(!pos.history.isPassForKo(pos.board,loc,op) &&
         !pos.board.isLegalIgnoringKo(loc,op,pos.history.rules.multiStoneSuicideLegal))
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

extern "C" KATAEVAL_EXPORT int kgeSetPosition(const int* locations, const int* ops, int count, int toPlay, double komi,
                                          const char* ruleText, int handicap) {
  if(!gHandle) { gErr = "No model loaded"; return 0; }
  try {
    if(count < 0 || !std::isfinite(komi)) throw std::runtime_error("Invalid SGF position");
    Rules rules = Rules::getTrompTaylorish();
    rules.multiStoneSuicideLegal = false; // NightyGo default for SGFs without RU.
    rules.komi = static_cast<float>(komi);
    bool fallback = ruleText && ruleText[0] && !Rules::tryParseRulesWithoutKomi(ruleText, rules, rules.komi);
    int status = fallback ? 2 : 1;
    if(handicap < 0 || handicap > gXLen*gYLen) throw std::runtime_error("Invalid SGF handicap");
    std::vector<RecordEvent> events;
    events.reserve(count);
    for(int i = 0; i < count; i++) events.emplace_back(ops[i], locations[i]);
    if(recordPosition && recordPosition->history.rules == rules && recordPosition->handicap == handicap &&
       recordPosition->history.presumedNextMovePla == toPlay && recordPosition->events == events) return status;
    auto next = std::make_unique<RecordPosition>(rules,handicap);
    replayRecord(*next, events);
    recordPlayer(*next, toPlay);
    next->events = std::move(events);
    recordPositionChanged(recordPosition.get(), *next);
    recordPosition = std::move(next);
    return status;
  } catch(const std::exception& e) {
    gErr = e.what();
    return 0;
  }
}

#include "nightygo-search.inc"

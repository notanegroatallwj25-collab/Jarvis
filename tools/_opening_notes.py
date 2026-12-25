"""Hand-written words for the popular openings: the idea, both plans, and what to watch out for.
Key = the moves. A lesson uses the longest key its opening starts with, so the Najdorf has its own words and other Sicilians get the Sicilian's.
Openings without words here get their plans from the position itself (tools\\_chess_explain.py)."""

# (idea, plan for White, plan for Black, watch out)
NOTES = {
"e4 e5": ("Both sides take the centre and get their pieces out fast.", "Develop the knights and bishops, castle, and break with d4.",
          "Keep the pawn on e5, develop quickly, and answer d4 or break with d5.", "The squares f2 and f7 are weak until you castle."),
"e4 e5 d4 exd4 c3": ("White gives one or two pawns to open lines for both bishops.", "Bishops to c4 and b2, then castle and attack f7 and the king before Black is developed.",
          "Take the pawns but give one back with d5 at the right moment, then trade pieces.", "Without quick play White is just pawns down. Black must not keep taking pawns while his king is in the centre."),
"e4 e5 Nf3 Nc6 Bc4": ("White puts the bishop on its most active square and looks at f7.", "Castle, play c3 and d4, or build slowly with d3 and attack the king side.",
          "Develop with bishop c5 or knight f6, castle, and free the game with d5.", "After knight f6, White has knight g5. Black should know the answer d5, and then knight a5."),
"e4 e5 Nf3 Nc6 Bc4 Bc5 b4": ("White gives the b pawn to win time for c3 and d4.", "Build the big centre with c3 and d4, castle, and attack f7 while Black's king is in the centre.",
          "Take the pawn, develop, and give it back when that lets you castle in peace.", "White needs energy: every quiet move helps Black."),
"e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5": ("White attacks f7 a second time on move four.", "Win the pawn, or give the knight on f7 and hunt the king if Black takes back on d5 with the knight.",
          "Answer with d5, and after the capture play knight a5 and get fast development for the pawn.", "Taking on d5 with the knight allows the Fried Liver sacrifice on f7."),
"e4 e5 Nf3 Nc6 Bb5": ("White puts pressure on the knight that protects e5.", "Castle, rook e1, c3 and d4: a strong centre and a slow build-up on the king side.",
          "Chase the bishop with a6 and b5, castle, and fight back in the centre with d5 or c5.", "White cannot win the e5 pawn at once: after taking c6 and e5, Black has queen d4."),
"e4 e5 Nf3 Nc6 Bb5 Nf6": ("Black attacks e4 at once and is happy with an early queen trade.", "Take the better pawns in the ending, or avoid it with d3 and keep the tension.",
          "A solid position with the two bishops. The king is safe in the centre once the queens are gone.", "Do not grab material before you castle: the e file opens quickly."),
"e4 e5 Nf3 Nc6 d4": ("White opens the centre on move three.", "Fast development, a strong knight on d4, and space for the pieces.",
          "Attack the knight on d4 with bishop c5 or the pawn on e4 with knight f6, and castle.", "The centre is open: a slow move can cost you the game on both sides."),
"e4 e5 Nc3": ("White protects e4 first and keeps f4 in reserve.", "Push f4, open the f file, and attack the king.", "Play knight f6 and answer f4 with d5 in the centre.",
          "Black should not take on f4 without thinking: after e5 his knight has to run."),
"e4 e5 Nc3 Nf6 f4": ("White attacks e5 like in the King's Gambit, but with the knight on c3 already protecting e4.", "Take on e5 or push to e5, open the f file, develop with knight f3, and attack the king.",
          "Hit back at once with d5. That is the only good answer.", "If Black takes on f4, the push e5 chases his knight home. White must watch the check with the queen on h4."),
"e4 e5 f4": ("White offers a pawn on move two to pull the e5 pawn away and open the f file.", "Knight f3, bishop c4, castle, and attack along the f file. Take the centre with d4.",
          "Take the pawn and give it back with d5, or hold it with g5 and accept a wild game.", "White's own king is open too: watch the check on h4."),
"e4 e5 Nf3 Nf6": ("Black attacks e4 instead of protecting e5.", "Take on e5 and get quick development and an open centre.", "Solid play: d6 first, and only then take on e4.",
          "After knight takes e5, Black must not take on e4 at once, because of queen e2."),
"e4 e5 Nf3 Nf6 Nxe5 Nc6": ("Black gives a pawn for fast pieces and many traps.", "Take, protect e4 with d3 or f3, play bishop e2 and c3, and keep the extra pawn.",
          "Bishop c5, knight g4, queen h4 or h5: go for f2.", "White should not hurry to castle and must watch f2. Against calm play Black has too little for the pawn."),
"e4 e5 Nf3 d6": ("Black protects e5 with a pawn: solid, but a little passive.", "Play d4 at once, develop freely, and use the extra space.", "Finish development, castle, and hold e5.",
          "Black's bishop on f8 is shut in. The pin with bishop g4 can lose to bishop c4 and queen b3."),
"e4 c5": ("Black fights for d4 from the side, so the game is not equal in shape and both sides can play for a win.", "Open the centre with d4, use the lead in development, and attack on the king side.",
          "Use the half-open c file and the extra centre pawn, and play on the queen side with a6 and b5.", "White attacks fast: Black must not forget his king while he plays on the queen side."),
"e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6": ("The small move a6 stops checks on b5 and prepares b5 and e5.", "Bishop e3, f3, queen d2, castle queen side and push the g pawn, or bishop g5 with f4.",
          "e5 or e6, then b5, bishop b7 and pressure on the c file and on e4.", "Sharp: one lost move decides. Sacrifices on e6, d5 and b5 are typical for White, rook takes c3 for Black."),
"e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6": ("Black's bishop on g7 becomes a dragon on the long diagonal.", "Bishop e3, f3, queen d2, castle queen side, then h4, h5 and trade the bishop on g7 with bishop h6.",
          "Castle, rook c8, knight e5 to c4, and open the c file. Rook takes c3 is a normal sacrifice.", "It is a race between two attacks: do not lose time."),
"e4 c5 d4 cxd4 c3": ("White gives a pawn for open c and d files and quick development.", "Knights c3 and f3, bishop c4, castle, queen e2 and rook d1 with pressure.",
          "Take the pawn, develop carefully with e6 and a6 or d6, and castle.", "Black must watch e5 pushes and knight b5. If White is slow, he is a pawn down for nothing."),
"e4 c5 c3": ("White wants to build a full centre with d4.", "Play d4, take back with the pawn, and develop behind the centre.", "Hit the centre at once with d5 or knight f6.", "The queen on d5 is safe, because the white knight cannot come to c3."),
"e4 e6": ("Black lets White have space and then attacks the centre with d5 and c5.", "Keep the centre pawn on e5, use the space, and attack on the king side.",
          "Attack d4 with c5, knight c6 and queen b6, and later open the f file with f6.", "Black's bishop on c8 is the problem piece. White's d4 pawn is the target."),
"e4 c6": ("Black prepares d5 and keeps his bishop on c8 free: solid and hard to break.", "Take space with e5, or develop freely after the trade on e4.",
          "Bring the bishop out to f5 before playing e6, then break with c5.", "In the main lines White can chase the bishop with h4. Black has less space, so do not be passive."),
"e4 d5": ("Black attacks e4 at once.", "Take, attack the queen with knight c3, and use the lead in development.", "Develop with knight f6, c6 and bishop f5 or g4, and stay solid.",
          "The black queen comes out early: do not lose more time with her."),
"e4 d6": ("Black lets White build a centre and attacks it later.", "Build with d4 and knight c3, then attack with f4 or bishop e3 and queen d2.", "Bishop g7, castle, and hit the centre with e5 or c5.",
          "Black must strike back in time, or the white centre rolls over him."),
"e4 g6": ("Black develops the bishop first and attacks the centre later.", "Take the centre with d4 and knight c3, develop calmly.", "Bishop g7, d6 or c5, and pressure on d4.", "Do not wait too long with the break in the centre."),
"e4 Nf6": ("Black invites the white pawns forward and wants to attack them.", "Take space with e5 and d4, but do not push too far.", "Attack the pawns with d6, bishop g4 and knight c6.", "Pawns that went too far are weak: White must support them."),
"d4 d5": ("Both sides hold the centre with pawns. The game is slower and full of plans.", "Press on d5 with c4 and play on the c file.", "Protect d5, develop, and free the game with c5 or e5.", "The c pawn often matters more than the knight's best square: do not block it too early."),
"d4 d5 c4": ("White offers a wing pawn to pull Black's pawn out of the centre.", "Knight c3, press on d5, take the centre with e4 when it is possible.",
          "Hold d5 with e6 or c6, or take on c4 and give it back for quick development.", "Black should not try to keep the pawn on c4 with b5: a4 breaks it."),
"d4 d5 c4 e6": ("Black holds the centre firmly.", "Bishop g5 or the trade on d5, then a pawn attack on the queen side with b4 and b5, or e4 in the centre.",
          "Bishop e7, castle, and free the position with c5 or by trading on c4.", "The bishop on c8 is passive: Black needs a plan for it."),
"d4 d5 c4 c6": ("Black protects d5 and keeps the way open for his bishop on c8.", "Develop, win back the c pawn if he takes it, and play e4.", "Take on c4 at the right moment, bring the bishop to f5 or g4, and stay solid.",
          "After queen b3, both b7 and d5 are attacked."),
"d4 d5 e4": ("White gives the e pawn for open lines and a quick attack.", "Knight c3, f3, develop, castle and attack on the king side.", "Take the pawn, develop with e6 or g6, and castle carefully.", "White must keep the pressure, or he is just a pawn down."),
"d4 d5 Nf3 Nf6 Bf4": ("White builds the same solid set-up against nearly everything: pawns on d4, e3 and c3, and the bishop outside.", "Bishop d3, knight d2, knight e5, and an attack on the king side.",
          "Play c5 and queen b6 against b2 and d4, and trade the strong bishop with bishop d6.", "White should answer queen b6 with queen b3 or by protecting b2. Playing on autopilot is the usual mistake."),
"d4 Nf6 Bf4": ("The London System: a solid set-up that is easy to learn.", "e3, bishop d3, knight f3 and d2, c3, then knight e5 and play on the king side.", "Hit d4 with c5, press on b2 with queen b6, or play a King's Indian set-up.",
          "Look what Black does before you play your usual moves."),
"d4 Nf6 c4 g6": ("Black lets White take the centre and attacks it with pieces.", "Take space and play on the queen side with c5.", "Bishop g7, castle, then e5 or d5.", "If Black waits too long, the centre crushes him."),
"d4 Nf6 c4 g6 Nc3 Bg7": ("The King's Indian: Black gives the centre now and attacks later.", "Knight f3, bishop e2, castle, close the centre with d5 and push c5 on the queen side.",
          "d6, castle, e5, and after d5 bring the knight away and push f5 for a king side attack.", "It is a race: White wins on the queen side, Black mates on the king side."),
"d4 Nf6 c4 g6 Nc3 d5": ("Black gives White a big centre in order to attack it.", "Build with e4 and develop so that the centre stands, then push d5.", "Bishop g7, c5, knight c6 and bishop g4: everything against d4.", "White's centre is strong only when it is protected."),
"d4 Nf6 c4 e6": ("Black keeps his options and controls e4.", "Knight c3 to prepare e4, or g3 for a calmer game.", "Bishop b4, b6 or d5, depending on White.", "Black should not let White play e4 for free."),
"d4 Nf6 c4 e6 Nc3 Bb4": ("Black pins the knight and stops e4.", "Use the two bishops and build the centre with f3 or e3.", "Trade on c3 and play against the doubled c pawns, with b6, c5 and d6.", "Black gives a bishop for the better pawns: keep the game closed."),
"d4 Nf6 c4 e6 g3": ("White puts the bishop on g2 and presses on the long diagonal.", "Castle, win back the pawn on c4 if Black takes it, and press on the queen side.", "Take on c4 and use the time, or stay solid with bishop e7 and c6.", "Black should develop his queen side early: that is where the pressure is."),
"d4 Nf6 c4 c5 d5 b5": ("Black gives a pawn for long-lasting pressure on the a and b files.", "Take, give a pawn back when needed, and finish development safely.", "a6, g6, bishop g7, castle, and rooks on the a and b files.", "The pressure stays even without queens, so White should not relax."),
"d4 Nf6 c4 c5": ("Black asks the d pawn to move forward and then attacks around it.", "Push d5, then e4, and use the space for e5 in the centre.", "e6 and the trade on d5, bishop g7, and a pawn march on the queen side.", "White's break e5 is the danger for Black."),
"d4 Nf6 c4 e5": ("Black gives a pawn for quick piece play.", "Take, develop, and give the pawn back for an easy game.", "Knight g4, bishop c5 or b4 and queen e7: win the pawn back and look at f2.", "White should not hold the pawn with f4 without knowing the lines. Watch the smothered checkmate on d3."),
"d4 e5": ("Black gives a pawn and sets traps.", "Take, develop knight f3 and answer queen e7 calmly with knight c3 or bishop f4.", "Knight c6, queen e7 and queen b4 check to win the pawn back.", "White must know the trap with queen b4 check and queen takes b2. With good play White is simply better."),
"d4 f5": ("Black takes the square e4 and plays for a king side attack.", "g3 and bishop g2, castle, and break with e4.", "Knight f6, e6 or g6, castle, and attack with queen e8 to h5.", "The move f5 weakens Black's own king: watch the diagonal from h5 to e8."),
"c4": ("White controls d5 from the side.", "Knight c3, g3 and bishop g2, with pressure on the light squares and b4 on the queen side.", "Take the centre with e5, or play c5 or a King's Indian set-up.", "Move orders matter: the game can change into another opening."),
"Nf3": ("White develops and waits before he shows his centre.", "g3, bishop g2, castle, and attack the centre with c4 or d4.", "Take the centre with d5 and develop normally.", "Black should not push the d pawn too far without support."),
"f4": ("White takes e5 under control from the side.", "Knight f3, e3 or g3, castle, and attack on the king side.", "d5, g6 and bishop g7, or the From gambit with e5.", "The diagonal to the white king is open: watch checks on h4."),
"b3": ("White's bishop goes to b2 and looks at e5 and g7.", "Bishop b2, e3, knight f3, and play against e5.", "Take the centre with e5 and d5 and develop.", "White should not let Black's centre roll forward for free."),
"b4": ("White takes space on the queen side and puts the bishop on b2.", "Bishop b2, e3, knight f3, and push on the queen side.", "Take the centre with e5 or d5.", "The pawn on b4 is easy to attack."),
"g4": ("A provocative move that wants the diagonal for the bishop.", "Bishop g2 and c4, with pressure on d5 and b7.", "Take the centre with d5 and e5 and stay calm.", "It weakens White's king side for the whole game."),
"e4 e5 Qh5": ("White hopes for checkmate on f7 on move four.", "Bishop c4 with the threat queen takes f7. When it does not work, bring the queen back.", "Knight c6, then g6 and knight f6, and win time by attacking the queen.",
          "Black must see the threat on f7 and on e5. White loses time with his queen against good answers."),
}

# words for single moves that are better than what the position alone can say: (moves so far + the move) -> words
WHY = {
"e4 e5 d4": "Attack the pawn on e5 at once.",
"e4 e5 d4 exd4 c3": "Offer more pawns to get the pieces out fast.",
"e4 e5 d4 exd4 c3 dxc3": "Black accepts the gambit.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2": "Black takes a second pawn and attacks the rook on a1.",
"e4 e5 d4 exd4 c3 dxc3 Bc4": "Do not take back. Bring the bishop out and aim at f7, the weakest point near the black king. This is the main line.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2": "Now both bishops point at the black king side. White is two pawns down, but far ahead in development.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5": "The best defence. Black gives a pawn back to free his pieces.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5 Bxd5 Nf6 Bxf7+": "The trick to remember. The king must take, and then nobody protects the black queen.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5 Bxd5 Nf6 Bxf7+ Kxf7 Qxd8": "Win the queen. Black gets it back, so stay calm.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5 Bxd5 Nf6 Bxf7+ Kxf7 Qxd8 Bb4+": "Check, and now the rook on h8 attacks the white queen.",
"e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5 Bxd5 Nf6 Bxf7+ Kxf7 Qxd8 Bb4+ Qd2": "Block with the queen, so White gets a bishop for it.",
"e4 e5 d4 exd4 c3 Qe7 cxd4 Qxe4+ Be3": "Block with this bishop. Not bishop to e2, because then the queen takes on g2.",
"e4 e5 f4": "Offer a pawn to pull Black's pawn away from the centre and open the f file.",
"e4 e5 Nf3 Nc6 Bb5": "Put pressure on the knight that protects e5.",
"e4 e5 Nf3 Nc6 Bc4 Bc5 b4": "Offer the b pawn to win time for c3 and d4.",
"e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5": "Attack f7 a second time: bishop and knight together.",
"e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Na5": "Attack the bishop. This is the safe way for Black, better than taking on d5.",
"e4 c5": "Fight for d4 from the side.", "e4 e6": "Prepare d5 with a solid pawn.", "e4 c6": "Prepare d5 and keep the diagonal of the bishop on c8 open.",
"e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6": "Stop checks on b5 and prepare b5.",
"d4 d5 c4": "Attack the centre pawn. The pawn on c4 can be won back if Black takes it.",
"d4 Nf6 c4 g6": "Prepare the bishop for g7, where it looks at the centre.",
"d4 Nf6 c4 e6 Nc3 Bb4": "Pin the knight that wants to help with e4.",
}

# lines that are written by hand; every other line comes from the book of openings and Stockfish: opening -> [(name, moves, levels)]
LINES = {
"Danish Gambit": [
    ("Main line: Black gives a pawn back", "e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5 Bxd5 Nf6 Bxf7+ Kxf7 Qxd8 Bb4+ Qd2 Bxd2+ Nxd2", 1),
    ("Trap: greedy Black takes on e4", "e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 Bb4+ Nc3 Nf6 Nge2 Nxe4 O-O Nxc3 Nxc3 Bxc3 Bxc3 O-O Qg4 g6 Qd4", 1),
    ("Black takes only one pawn", "e4 e5 d4 exd4 c3 dxc3 Bc4 d6 Nxc3 Nc6 Nf3 Nf6 Qb3 Qd7 Ng5", 1),
    ("Black declines with d5", "e4 e5 d4 exd4 c3 d5 exd5 Qxd5 cxd4 Nc6 Nf3 Bg4 Be2 Bb4+ Nc3 Bxf3 Bxf3 Qc4 Qb3", 2),
    ("Black takes both pawns and plays d6", "e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d6 Qb3 Qd7 Nc3 Nc6 Nd5", 2),
    ("Black declines with queen e7", "e4 e5 d4 exd4 c3 Qe7 cxd4 Qxe4+ Be3 Nf6 Nc3 Bb4 Ne2 O-O a3 Bxc3+ Nxc3", 2),
    ("Black plays knight f6", "e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 Nf6 e5 d5 exf6 dxc4 Qxd8+ Kxd8 fxg7 Bb4+ Nc3 Rg8 O-O-O+", 3)],
}
# moves that are fine but not the lesson's move, with their own words: (moves so far, the move) -> words
ALSO = {
("e4 e5 d4 exd4 c3 dxc3", "Nxc3"): "That is a good move too, the safe way with only one pawn given. In the main line you give two.",
("e4 e5 d4 exd4 c3 dxc3", "bxc3"): "Many people play that, but it is slow and gives Black an easy game.",
("e4 e5 d4 exd4", "Qxd4"): "That is the Center Game, another opening. Black wins time by attacking your queen.",
("e4 e5 d4 exd4", "Nf3"): "That is a good move, but it leads to the Scotch, not to the Danish.",
}
POPULAR = ["Italian Game", "Ruy Lopez", "Scotch Game", "Vienna Game", "King's Gambit", "Danish Gambit", "Evans Gambit", "Fried Liver Attack", "Queen's Gambit", "London System", "Catalan Opening", "English Opening",
           "Smith-Morra Gambit", "Blackmar-Diemer Gambit", "Sicilian Defense", "Sicilian Najdorf", "Sicilian Dragon", "French Defense", "Caro-Kann Defense", "Scandinavian Defense", "Petrov's Defense", "Stafford Gambit",
           "King's Indian Defense", "Nimzo-Indian Defense", "Grünfeld Defense", "Slav Defense", "Queen's Gambit Declined", "Dutch Defense", "Benko Gambit", "Budapest Gambit", "Englund Gambit", "Pirc Defense"]


def notes_for(moves):
    """(idea, White, Black, watch out) of the longest known start of these moves, and how many moves it covers; (None, 0) if there is none."""
    moves = list(moves)
    for n in range(len(moves), 0, -1):
        got = NOTES.get(" ".join(moves[:n]))
        if got:
            return got, n
    return None, 0

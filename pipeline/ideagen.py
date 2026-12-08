"""Novelty seed generator (Claude-free, cheap). Prints random combinations of physics mechanics, goals, participants,
twists and camera/presentation so the planner can push past obvious ideas. The planner refines the best seeds,
scores them (INVENTION.md) and prototypes the winner. Usage: python pipeline/ideagen.py [n] [seed]"""
import random
import sys

MECHANICS = ["spinning blades", "growing balls", "magnets that attract/repel", "springs and ropes", "conveyor belts",
             "portals", "bumpers that charge up", "gravity that flips", "wind zones", "breakable walls",
             "rising lava/water", "pendulums", "gears and rotating platforms", "bouncy trampolines", "sticky goo",
             "splitting balls (1 becomes 2 on hit)", "chain reactions / dominoes", "cannons", "orbiting planets",
             "soft bodies", "ropes that snap", "mirror lasers", "shrinking floor tiles", "tilting board"]
GOALS = ["last one standing", "first to the finish", "capture the most territory (paint the floor)",
         "push the others off", "king of the hill (hold the top longest)", "collect the most coins",
         "tug of war", "escape the maze", "survive the longest", "score goals (physics football)",
         "climb the highest", "break the target first", "elimination bracket / tournament", "no winner: satisfying loop",
         "predict the outcome (probability reveal)", "build up then collapse (chain reaction)"]
PARTICIPANTS = ["countries (flags)", "colors", "planets", "fruits (drawn simply)", "numbers 1–N", "letters A–Z",
                "emoji-free simple animals (circles with ears)", "dice", "chess pieces (drawn)", "music notes",
                "viewer-requested names from comments", "elements of the periodic table", "1 vs 100 tiny balls"]
TWISTS = ["the underdog gets stronger every time it is hit", "every 5 s the rules change",
          "eliminated balls become obstacles", "the arena slowly rotates", "only one exit, and it moves",
          "the winner of round 1 starts the next round handicapped", "balls merge when they touch",
          "music notes play on every bounce (original melody)", "a countdown forces a sudden-death finale",
          "two teams of mixed balls", "the camera zooms out to reveal a bigger arena", "slow motion at the decisive hit"]
FORMAT = ["Short 20–35 s", "Short 45–58 s", "long-form 8–15 min tournament", "long-form relaxing loop 10+ min",
          "series episode (Part N)", "interactive: 'comment and we simulate it'"]


def seeds(n=12, seed=None):
    r = random.Random(seed)
    for _ in range(n):
        yield {"mechanic": r.choice(MECHANICS), "goal": r.choice(GOALS), "participants": r.choice(PARTICIPANTS),
               "twist": r.choice(TWISTS), "format": r.choice(FORMAT)}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    s = int(sys.argv[2]) if len(sys.argv) > 2 else None
    for i, d in enumerate(seeds(n, s), 1):
        print(f"{i:2d}. {d['participants']} | {d['mechanic']} | goal: {d['goal']} | twist: {d['twist']} | {d['format']}")

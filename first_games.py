from catanatron.game import Game
from catanatron.models.player import Color, RandomPlayer
from catanatron.players import ValueFunctionPlayer\

wins = 0
for seed in range(20):
    players = [
        ValueFunctionPlayer(Color.RED),
        ValueFunctionPlayer(Color.BLUE),
        ValueFunctionPlayer(Color.ORANGE),
        ValueFunctionPlayer(Color.WHITE),
    ]
    game = Game(players, seed=seed)
    
    winner = game.play()
    print("game", seed + 1, "winner:", winner.value)
    if winner == Color.RED:
        wins = wins + 1

print("Random won", wins, "of 20")

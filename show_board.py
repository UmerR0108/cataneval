from catanatron.game import Game
from catanatron.models.player import Color, RandomPlayer
from catanatron.players import ValueFunctionPlayer\

for seed in range(3,4):
    players = [
        ValueFunctionPlayer(Color.RED),
        ValueFunctionPlayer(Color.BLUE),
        ValueFunctionPlayer(Color.ORANGE),
        ValueFunctionPlayer(Color.WHITE),
    ]
    game = Game(players, seed=seed)

    while game.state.num_turns < 40 or len(game.playable_actions) < 5:
        game.play_tick()

    board = game.state.board

    print("TILES")
    for spot, tile in board.map.land_tiles.items():
        robber = ""
        if spot == board.robber_coordinate:
            robber = "<- robber"
        corners = sorted(tile.nodes.values())
        print(tile.resource, tile.number, "corners", corners, robber)

    print("BUILDINGS")
    for corner, (color, kind) in board.buildings.items():
        print(color.value, kind, "on corner", corner)

    print("TURN", game.state.current_color().value)
    print("LEGAL MOVES")
    for move in game.playable_actions:
        print(move.action_type.value, move.value)
    state = game.state
    seat = state.colors.index(state.current_color())
    print("CARDS IN HAND")
    for card in ["WOOD", "BRICK", "SHEEP", "WHEAT", "ORE"]:
        count = state.player_state["P" + str(seat) + "_" + card + "_IN_HAND"]
        print(card, count)

    print("POINTS")
    for i in range(4):
        points = state.player_state["P" + str(i) + "_VICTORY_POINTS"]
        print(state.colors[i].value, points)

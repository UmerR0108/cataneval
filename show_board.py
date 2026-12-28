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
    print(color.value, kind, "touches")
    for spot, tile in board.map.land_tiles.items():
        if corner in tile.nodes.values():
            if tile.resource is None:
                print("   ", "DESERT")
            elif spot == board.robber_coordinate:
                print("   ", tile.resource, tile.number, "(robber)")
            else:
                print("   ", tile.resource, tile.number)
    print("TURN", game.state.current_color().value)
    print("LEGAL MOVES")
number = 1
for move in game.playable_actions:
    kind = move.action_type.value
    if kind == "MARITIME_TRADE":
        give = []
        for card in move.value[:4]:
            if card is not None:
                give.append(card)
        print(number, "Trade", len(give), give[0], "for 1", move.value[4])
    elif kind == "END_TURN":
        print(number, "End turn")
    elif kind == "BUY_DEVELOPMENT_CARD":
        print(number, "Buy a development card")
    else:
        print(number, kind, move.value)
    number = number + 1

    print("POINTS")
    for i in range(4):
        points = state.player_state["P" + str(i) + "_VICTORY_POINTS"]
        print(state.colors[i].value, points)

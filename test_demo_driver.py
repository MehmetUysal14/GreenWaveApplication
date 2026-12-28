from types import SimpleNamespace

from demo_driver import edge_of, is_lane_leader, pick_user_vehicle, vehicle_dto


def fake_traci(routes=None, lanes=None, next_tls=None):
    routes, lanes, next_tls = routes or {}, lanes or {}, next_tls or {}
    return SimpleNamespace(
        vehicle=SimpleNamespace(
            getRoute=lambda v: routes[v],
            getNextTLS=lambda v: next_tls.get(v, ()),
        ),
        lane=SimpleNamespace(getLastStepVehicleIDs=lambda l: lanes.get(l, ()),
                             getLength=lambda l: 1000.0),
    )


def test_edge_of():
    assert edge_of("123#4_2") == "123#4"
    assert edge_of("e_0") == "e"


def test_pick_user_vehicle_requires_enough_lit_edges():
    tc = fake_traci(routes={"a": ["x", "y"], "b": ["l1", "l2", "m", "l3", "l4"]})
    controlled = {"l1", "l2", "l3", "l4"}
    assert pick_user_vehicle(tc, ["a", "b"], controlled, min_lights=4) == "b"
    assert pick_user_vehicle(tc, ["a"], controlled, min_lights=1) is None


def test_pick_user_vehicle_min_route_length():
    tc = fake_traci(routes={"short": ["l1", "l2"], "long": ["l1", "l2", "l3", "l4"]})
    controlled = {"l1", "l2", "l3", "l4"}
    assert pick_user_vehicle(tc, ["short", "long"], controlled, 2, min_route_m=3000) == "long"
    assert pick_user_vehicle(tc, ["short", "long"], controlled, 2, min_route_m=0) == "short"


def test_lane_leader_detection():
    nt = {"u": (("t", 0, 120.0, "r"),), "ahead": (("t", 0, 60.0, "r"),), "behind": (("t", 0, 200.0, "r"),)}
    tc = fake_traci(lanes={"L": ["behind", "u", "ahead"]}, next_tls=nt)
    assert is_lane_leader(tc, "u", "L", 120.0) is False
    tc2 = fake_traci(lanes={"L": ["behind", "u"]}, next_tls=nt)
    assert is_lane_leader(tc2, "u", "L", 120.0) is True


def test_vehicle_dto_plain_and_user():
    plain = vehicle_dto("v1", 37.87, 32.48, 41.234)
    assert plain["advisoryAction"] is None and "distanceToTlsM" not in plain
    advice = {"recommendedSpeedKmh": 32.0, "advisoryAction": "DECELERATE_GLIDE",
              "tlsId": "t0", "predictedTimeToGreenSec": 7.56}
    u = vehicle_dto("v2", 37.87, 32.48, 45.0, advice, dist=133.33, light="r")
    assert u["recommendedSpeedKmh"] == 32.0 and u["targetTlsId"] == "t0"
    assert u["predictedTtgSec"] == 7.6 and u["distanceToTlsM"] == 133.3 and u["targetLightState"] == "r"

from hass_hlss.ha import HomeAssistant


def test_subscribe_entities_stream():
    ha = HomeAssistant("https://hass.example:8123/", "t", ["switch.a", "sensor.t"])
    assert ha.ws_url == "wss://hass.example:8123/api/websocket"
    # first event: full states under "a"
    assert ha.apply({"a": {"switch.a": {"s": "off", "a": {}}, "sensor.t": {"s": "21.5", "a": {}}}}) == {
        "switch.a", "sensor.t"}
    # attribute-only change: no state change
    assert ha.apply({"c": {"switch.a": {"+": {"a": {"x": 1}, "lc": 1.0}}}}) == set()
    assert ha.apply({"c": {"switch.a": {"+": {"s": "on", "lc": 2.0}}}}) == {"switch.a"}
    assert ha.states == {"switch.a": "on", "sensor.t": "21.5"}
    assert ha.apply({"r": ["sensor.t"]}) == {"sensor.t"} and "sensor.t" not in ha.states

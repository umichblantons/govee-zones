# Govee Zones

Moving light for Home Assistant that paints every zone of a Govee lamp on its own, 50 times a second, and carries the same motion through the rest of your color lights.

- **Local only.** It talks to the lamps on your own network. No Govee account, no cloud, no API key.
- **Nothing changes for your lamps.** It runs beside the built-in [Govee lights local](https://www.home-assistant.io/integrations/govee_light_local) integration and uses the lamps that integration found. Names, entities, automations, scenes and Apple Home stay as they are.
- **A beat.** Every mode has one steady pulse. Every lamp pulses once in a bar, in the same shape, and light needs the same time from each lamp to the next. What changes every four bars is the order: one after the other, in turns, back, or from the middle to both ends. Christmas is different, like the lights on a tree: every lamp has the opposite color of the lamps next to it, and once in a bar they trade. No lamp goes out for that: in a lamp with zones one color pushes the other out, its edge gliding from zone to zone so that they look like one light, and a bulb changes its color in a dim moment. Nothing is random, and a mode always starts with its first bar.
- **Deep colors.** Made for LEDs in a room, not for a screen: no hidden white, green balanced against red, and opposite colors change places in the dark, so a wall never turns yellow between red and green. Bulbs that fade by themselves do the same. A small globe of frosted glass gets deep colors only, without white, gold, mint or cyan, and no more light than each color can take.
- **One room, one motion.** Tell it where each lamp stands and colors travel from lamp to lamp. Color bulbs of other makes join in, in small steps timed so that they keep up with the lamps. Bulbs with habits of their own are listed by model in `const.py` (`HABITS`). A Govee bulb that was added through Matter takes its colors directly once LAN Control is on in the Govee Home app.
- **Keeps going.** The animation runs in its own thread, so a busy Home Assistant does not make the light stutter.

## Modes

Northern lights, Fireside, Ocean, Christmas, Shooting stars, Sunset, Snowfall, Party, Thunderstorm, Fireworks, Neon, Lava lamp.

**Rainbow** is for a single light rather than a home: once through all colors in 40 seconds, at the brightness you give it.

Every mode is one scene for the whole home: light walks from lamp to lamp in the order of their positions, up a tall lamp and on to the next, up the first bar of a pair and down the second. Lamps that lie flat, like light bars under a cabinet, take the start and the end of every bar (`along: [0.72, 0.86, 0.68, 0.52]`), and the light runs along them. 
A tall lamp in a room of its own (`alone: true`) keeps the beat of the home but plays its own part, made for a single column of zones: it fills up and empties, light flies up and down it, it opens from its middle; a fire burns up from the floor, surf washes up the lamp, stars and snow fall through it. For a lamp with zones, `SOLO` in `render.py` holds these parts.

Thunderstorm, Fireworks and Party contain flashes, never more than three in a second, at any speed.

## Lamps

| Model | Lamp | Zones |
| --- | --- | --- |
| H6076 | Corner floor lamp | 7 |
| H6056 | Pair of light bars | 6 on each bar |
| H1630, R1630 | Lantern floor lamp | 4 |

Other Govee lamps with **LAN control** move as one color. If yours has zones, give their number in the `zones` field, find the right one with the *Paint zones* action, and open an issue so it can be added.

## Install

1. In the Govee Home app, turn on **LAN control** for each lamp, and set up **Govee lights local** in Home Assistant.
2. In the Marketplace, add `https://github.com/umichblantons/govee-zones` as a custom repository of the type *Integration*, and download it.
3. Go to **Settings > Devices & services > Add integration** and choose **Govee Zones**.

## Use

```yaml
action: govee_zones.play
data:
  entity_id: light.floor_lamp
  mode: Ocean
  along: 0.3    # where the lamp stands: 0 at one end of the home, 1 at the other
  level: 80     # the brightest it gets, in percent
```

| Action | What it does |
| --- | --- |
| `govee_zones.play` | Starts a mode, or adjusts the one that is playing. Lamps in the same mode move together, even if they were started at different times. |
| `govee_zones.speed` | Makes a mode run faster or slower, from 10 to 400 percent, without a jump. |
| `govee_zones.release` | Fades lamps back to the color, brightness and on/off state they had before. A lamp that was off takes its own color back before it goes out, and one that is switched off in the middle of a mode gets it back when it comes on again. |
| `govee_zones.usual` | Says which color a lamp has when no mode plays, even while it is off. |
| `govee_zones.paint` | Shows fixed colors for a while, to find out which zone is which. |

`sensor.govee_zones_playing` says how many lamps are in a mode and, in its `lamps` attribute, which.

While a mode plays:

- turning a lamp off turns it off, from anywhere;
- dimming it dims the mode;
- giving it a color, from the app, an automation or a scene, takes it out of the mode.

A dashboard can follow the colors live with the websocket command `govee_zones/live`.

## Development

```
pip install pytest-homeassistant-custom-component govee-local-api
pytest
```

The tests run the add-on against pretend lamps on the loopback network, with the real built-in Govee integration in between. After changing a mode in `render.py`, reload the integration; no restart is needed.

## Credits

The per-zone messages were worked out by others, and this add-on is written from their descriptions: [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB), [govee-mirror](https://github.com/Replica-/govee-mirror), [govee-local-api](https://github.com/Galorhallen/govee-local-api) and [Govee-Loxone-Integration](https://github.com/ITworks-EDV/Govee-Loxone-Integration), which found the four zones of the lantern lamp.

Not affiliated with Govee.

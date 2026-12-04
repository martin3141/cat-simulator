# Cat Simulator

A singing, fish-eating tamagotchi cat for your terminal, written in Python.

```
     /\_____/\
    /  ^   ^  \
   ( ==  w  == )      ♪ Oh fishy, fishy, in the sea... ♫
    )         (       )
   (           )     /
  ( (  )   (  ) )   _/
 (__(__)___(__)__)
```

## Run

```
python3 cat_sim.py
```

Standard library only (Python 3.8+). Needs a terminal at least 80x24.
Sound is synthesized on the fly and played with `pw-play`, `paplay` or `aplay` if one is available.

## How to play

Keep your cat's **Fullness**, **Happiness**, **Energy** and **Health** up. Stats drain in real time,
and (more gently) while the game is closed. Neglect it and your cat runs away.

| Key | Action |
|-----|--------|
| `f` | Feed fish: Sardine, Salmon, Tuna, or a rare Golden Koi |
| `s` | Sing one of four original songs, karaoke style, with real meowing |
| `p` | Pet (but not too much...) |
| `y` | Play with yarn |
| `z` | Sleep / wake |
| `m` | Mute / unmute |
| `q` | Save and quit |

Progress is saved to `cat_save.json` next to the script.

## Creators

Created by **[Charley Roberts](https://github.com/charleyr0)** and [martin3141](https://github.com/martin3141).

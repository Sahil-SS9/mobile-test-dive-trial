# mobile-test-dive-trial

The first phone trials for Mobile Test Dive, run on GitHub's own Android emulator and iPhone Simulator.
It holds only Tiny Todo, the demo app, and the files for the trials.

| Workflow | What it shows |
| --- | --- |
| `ground.yml` | Each phone starts, one tap is filmed, and clearing Tiny Todo changes nothing else on the phone |
| `by-hand.yml`, `by-hand-agent-device.yml` | One planted bug is repeated three times, a false fix doesn't pass, and a real one does |
| `measure.yml` | 20 paths in real apps, recorded and then replayed from a fresh start, with either controller. `fixed` follows `tests/goals.json` and needs no key. `agent` lets a model find its own way |

`python3 -m unittest discover -s tests` checks the recorder without a phone.

Each run keeps its films, pictures and results as an artifact for 90 days.

Tiny Todo and `scripts/build` come from [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers), under the MIT licence. [phonedriver](https://github.com/hridaya423/phonedriver) is a separate program under AGPL-3.0: these workflows download its released binary through its own action, and copy none of its code. See `NOTICE`.

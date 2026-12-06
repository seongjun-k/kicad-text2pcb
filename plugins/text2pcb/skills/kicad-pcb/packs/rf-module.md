# Rule pack: RF module

When to read: placement and zone stages of boards using a module with a built-in antenna (ESP32 module etc.).

- Under the antenna of an RF module (ESP32 module etc.) copper and zones are forbidden on all layers, including the inner GND plane. Put a keepout zone (no track/via/fill) on all layers, sized per the module datasheet's recommended area.
- Keepout command (under the antenna, all layers, `--layer` per layer): `kce -p $P pcb zone keepout --layer F.Cu --layer In1.Cu --layer In2.Cu --layer B.Cu --rect x,y,w,h` → `kce -p $P pcb zone fill`.
- Antenna position: `references/placement.md` (edge corner). Write the antenna orientation and keepout in the "고속·RF" section of design-spec.

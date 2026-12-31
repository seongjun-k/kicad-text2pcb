# Rule pack: RF module

When to read: placement and zone stages of boards using a module with a built-in antenna (ESP32 module, Raspberry Pi CM4/CM5 etc.). RF parts, mixers or a fast ADC on the board itself: `packs/rf-shield.md`.

- Under the antenna of an RF module (ESP32 module etc.) copper and zones are forbidden on all layers, including the inner GND plane. Put a keepout zone (no track/via/fill) on all layers, sized per the module datasheet's recommended area.
- Plug-in computer modules (Raspberry Pi CM4, CM5) have an antenna too, and their connector footprints carry no keepout. Take the window from the datasheet figure and measure it from the module outline, not from a connector: on a CM5 it is 6.5mm deep on the left side, from 18.5 to 29.5mm above the lower edge. Put that side of the module on the board edge, or write in the report that Wi-Fi needs the external antenna.
- Keepout command (under the antenna, all layers, `--layer` per layer): `kce -p $P pcb zone keepout --layer F.Cu --layer In1.Cu --layer In2.Cu --layer B.Cu --rect x,y,w,h` → `kce -p $P pcb zone fill`.
- Antenna position: `references/placement.md` (edge corner). Write the antenna orientation and keepout in the "고속·RF" section of design-spec.

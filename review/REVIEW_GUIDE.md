# Visual check guide (P13)

Each chip is a true-colour 3 m PlanetScope crop, 192 m × 192 m, with a yellow ring around one detection. Shorelines can look diagonal or curved. North is up.

Label the object **inside the ring**:

- **boat**: a vessel or barge on the water. Usually an elongated patch (roughly 10–90 m long) that is brighter or darker than the water around it. Includes barges tied together, dredgers, ferries and boats moored against the bank.
- **not**: no vessel. For example, a riverbank edge, sandbar or island tip, vegetation, floating debris, a wave or sun-glint streak, a cloud or haze speck, a shadow, or an image artefact.
- **unclear**: can't tell at this resolution (for example, a tiny or very faint speck, or an object half-cut by the bank).

Rules:
- Judge only the ringed object, not other boats in the chip.
- If the ring sits on a pontoon or jetty with no vessel, label **not**.
- If you're unsure between boat and not, use **unclear**. Don't guess.

Labels go in `labels_<reviewer>.json` as `{"1": "boat", "2": "not", "3": "unclear", ...}`, keyed by chip number.

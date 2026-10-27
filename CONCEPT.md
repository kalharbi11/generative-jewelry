# Concept and visual language

This document is about *why* the project looks and behaves the way it does:
the idea, the references, the visual system and the decisions behind the
interface. The technical side is in [`README.md`](README.md).

Statements marked **(owner)** are the founder's own words and intentions.
Everything else describes the current design or interprets it, and should be
corrected wherever it does not match the founder's view. Sections marked
*to write* are open for the founder.

---

## 1. The idea

**(owner)** A jewelry brand with "an innovative way for a unique user
experience where they can slightly customize the design and it's made to
order." There are a few designs (five rings planned to start). "You choose a
design seed, which is the core module, that you can modulate to get different
iterations from it." The customer adjusts it, pays, and that "automatically
generates an STL file that we then print and cast and ship."

What follows from that:

* **A seed, not a product.** Each design is a *system*, a program with a
  character, rather than a fixed object. The studio designs the system and its
  limits; the customer chooses one point inside it. Every ring is one of a kind,
  but every ring is unmistakably *that* seed.
* **Slight, not total, customization.** Five parameters, each 0–100, with **50
  as the studio's own version**. The extremes push calmer or bolder but never
  leave the design's character, and never leave what can be cast. The customer
  is a co-author, not a CAD operator.
* **The recipe is the object.** The specimen code (`50-59-84-17-51/0.3.0.0.0`
  plus the size) is the complete ring. The same code always grows the same
  geometry. It can be printed on the certificate and the box, shared as a link,
  and re-made years later.
* **Regenerate.** Each parameter has its own seed. *Regenerate* re-rolls one
  layer, like a different stone from the same riverbed, while everything else
  stays. It turns the configurator from "adjusting settings" into *finding*
  a ring.

## 2. The seeds: process as form

Each design borrows a natural process (weathering, erosion, melting, cutting)
and expresses it as a set of forces the customer can turn up or down.

| Seed | Process | What the parameters mean |
|---|---|---|
| **01 Rock** | a river stone, worked by hand | *form* how rocky, *cuts* chisel facets, *flow* how it wanders and leans on the finger, *mass* weight of the top, *shards* chipped facets |
| **02 Desert** | wind and heat | *form* dune height and spread, *ridge* soft dunes → knife crests, *melt* a molten, folded skin, *erosion* caves and honeycomb worn into the top, *lace* the underside dissolving into strands |
| **Rock Field** (class project) | geological weathering of a panel | terrain, strata (hard and soft bands), flutes (runnels), caves (Remarkable Rocks), honeycomb (tafoni), melt and drips. A study of the same vocabulary at architectural scale, for CNC-cut foam |

Shared formal language across the seeds:

* **Heavy top, quiet underside.** Relief and mass concentrate on the visible
  top of the ring and fade toward the palm side, for comfort and so the ring
  reads from above.
* **The bore is always exact and smooth.** However wild the outside, the inside
  is a precise, comfortable cylinder sized to the finger: nature outside, fit
  inside.
* **Castability as aesthetic.** Lost-wax casting sets hard limits: minimum wall,
  minimum feature, minimum gap, no sealed voids, no floating pieces. These are
  built into the generators, so features near a limit *soften* instead of
  failing. The rings look like a process stopped at the right moment, never
  like a broken mesh.
* **Silver as the default material** (925 sterling). The viewer renders a
  warm, polished silver on a pale stone-grey plate.

*To write:* the personal story behind the seeds, why rocks and deserts, what
the next three seeds are, and how the brand name relates to the idea.

## 3. Positioning and references

**(owner)** The website should be "innovative, scientific, like how Ffern
fragrance represents itself in its ads, as clean as Teenage Engineering, but at
the same time as elegant and minimal as Aesop." And: "the visualizer is already
doing a lot, so the other stuff needs to be minimal."

How those three pull together:

| Reference | Taken from it |
|---|---|
| **Ffern** | process data treated as poetry (batch, ingredients, ageing shown as quiet numbers); scarcity and ritual; one object at a time |
| **Teenage Engineering** | precision, clarity of controls, a control means exactly one thing, technical type used warmly |
| **Aesop** | restraint, warm neutrals, generous space, editorial calm, nothing shouting |

Image references the founder collected (kept in the founder's own files):
a technical spec sheet with a highlighted black row and a "construction"
drawing; hairline product grids (SKKN, OIOI); a split product page with boxed
size options and a split black *Add to cart* bar (mone); a minimal price-range
slider (Sklum); pricing cards with large light numerals; audio-plugin knobs
(Neutone and a white EQ panel).

**(owner)** Early hardware-style references were judged "too techy". The
direction moved toward the editorial ones. That decision matters: the
interface should read as a *quiet catalogue page that happens to be an
instrument*, not as software or a synthesizer.

*To add:* save the reference images in the repo (e.g. `docs/references/`) or
link to the moodboard, so future collaborators see the same pictures.

## 4. The interface: "line and dot"

Four directions were sketched (spec-sheet rows, grid cells, line and dot,
drawn dials). **Line and dot** was chosen and built:

* **The ring gets the stage.** A large, pale plate with the ring slowly
  turning until the visitor grabs it. No shadows, no decoration. Small mono
  captions sit in the corners: *Drag to rotate*, *■ Live*.
* **Controls are a quiet strip.** Five equal columns separated by black
  hairlines. Each control is just a **1 px line and a black dot**, a boxed
  number, and a word or real unit beside it. The dot grows slightly while
  dragged; the line has a tick at 50 (the studio value) with a soft snap.
* **Real units, not abstract numbers.** The readout says "14 chisel cuts",
  "Wall 3.3 mm", "52% chipped", "Dunes 1.2 mm", "Molten". It makes the
  parameters physical and gives the page its scientific, specimen-like tone.
* **End words instead of min/max:** calm ↔ bold, few ↔ many, still ↔ drift,
  fine ↔ heavy, clean ↔ shattered; low ↔ tall, soft ↔ sharp, crisp ↔ molten,
  solid ↔ eroded, plain ↔ lace.
* **Regenerate is a word, not an icon.** A small, thin, outlined text button
  *regenerate* (founder's request), with the variation number (`· 02`) when
  re-rolled.
* **Specimen data instead of marketing.** The intro column is one paragraph of
  description and a hairline table: Specimen code, Material, Weight, Min. wall,
  Band width. These are measured from the actual generated ring, live.
* **Order is the last step of the strip.** On desktop it is a solid black
  column ending the console with the price set large and light. On phones it
  is a small black box in the corner (**(owner)**: it should not cover the
  screen). Price follows the silver weight (placeholder formula).
* **Seeds as a numbered index.** `01 Rock  02 Desert  03 —  04 —  05 —`. The
  empty numbers are part of the design: a collection still being written.

### Phones

**(owner)** All parameters must be visible with the ring on one screen,
without scrolling; the ring may be smaller. Upright, each control is two short
lines (label, readout, *regenerate* / number box, line). Sideways, the ring sits
left and the controls stack on the right.

## 5. Visual system

| Element | Choice |
|---|---|
| Page | warm off-white `#f1f0ec` |
| Viewer plate | pale stone grey `#e9e8e4` |
| Ink | near-black `#151515`; muted text `#8b8984`; hairlines `#d4d2cc` (light) and `#151515` (structure) |
| Accent | none. Black is the only emphasis (selected size, active order box, pressed *regenerate*) |
| Type | **Inter** 300/400/500 for text and large numerals; **IBM Plex Mono** for labels, captions, codes (uppercase, letter-spaced, about 10 px); Plex Mono 300 for *regenerate* |
| Lines | 1 px only; black hairlines build the grid, light ones divide rows |
| Shapes | square corners everywhere; no shadows, gradients or rounded cards |
| Material in 3D | polished metal, slightly warm (`#f2f0eb`), soft studio reflections, transparent background so the plate colour shows |
| Motion | minimal: slow auto-rotate, a brief flash on *regenerate*, a thin sweeping line while solving. Frequent actions (dragging) have no animation |
| Wordmark | placeholder “brand.” in Inter 500, lowercase |

## 6. Principles to keep

1. **The ring is the hero.** Every new element must be quieter than the 3D view.
2. **Every control is physical.** If a parameter cannot be described in a word
   or a unit, it should not be a customer control.
3. **50 is the design; the range is the gift.** Defaults are the studio's
   piece; customization is a respectful deviation.
4. **Never offer what cannot be made.** Castability lives in the generator, not
   in warnings.
5. **One code, one ring.** Anything shown to the customer must be reproducible
   from the specimen code and size.
6. **Editorial, not technical.** When in doubt, choose the Aesop answer over the
   software answer.

## 7. Open questions (to write)

* Brand name, wordmark and tone of voice.
* Materials beyond silver (gold? finishes?) and how they appear in the viewer.
* Packaging and certificate: how the specimen code is printed and presented.
* Photography and how real cast pieces relate to the rendered ones.
* The remaining seeds (03–05): processes and characters.
* Pricing logic (by weight, by seed, by complexity?).

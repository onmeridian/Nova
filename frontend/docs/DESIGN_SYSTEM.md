# Nova design system

Live reference: run the app and open `/design-system` (development builds only).

## Identity

Nova is Meridian's product with its own mark: the **eight-point compass star**. Long points are violet, short points take the text colour. Next to the Meridian logo it reads `Meridian | ✦ Nova`; in tight spaces the star stands alone (`NovaMark`). The full compass (`NovaCompass`) appears on the landing page, account pages and Overview.

Every agent has its **own star** (`AgentMark`), drawn from its name: point lengths vary and one violet point is its heading. While Nova works, its star turns (`<NovaMark working />`); use that instead of a spinner for page-level waits. Replies use `ThinkingLine`, which adds a playful line that changes every few seconds.

Overview and Chats share their logo, sidebar, compass and prompt box (`src/styles/motion.css`). Use `ChatsLink` to move between them so those pieces glide across. Every other page opens with `PageEnter`: it fades in and its sections rise one after another. Put `stagger` on a card grid so cards arrive one by one, and `reveal` on landing sections that rise as they scroll into view. Each page has one movement of its own: the star map draws its lines, artifact sketches draw themselves, the builder's dial sweeps round and usage bars fill. All of it switches off when the system asks for reduced motion.

People have their own avatars: a star badge (`StarAvatar`, rounded and colourful so it never looks like an agent), initials, or a photo, cropped to a small square in the browser and saved on their profile. An agent's dot (`status-dot`) blinks green while it works, is amber when it needs an answer and violet when it has finished; idle agents have none.

Overview shows every agent on a `StarMap`: dots are sub-agents, lines join agents that share a tool. Everything on it comes from real agent data. The builder uses the same star (`AgentPreview`), and artifacts are shown by type with `ArtifactThumb`.

## Principles

1. **Ink first.** Near-black, white and grey do the work. Dark is the default theme; light is fully supported.
2. **Violet is a signal.** The star, the current item, links, focus and live state. Never a background, never a button fill (except Send).
3. **Cards with an edge.** `panel nova-card`: hairline border and a short top line that runs across in violet on hover.
4. **Big type, few words.** Space Grotesk headings, tight tracking, sentence case. Name things after what people do.
5. **Honest numbers.** Show measured values only. No glows, gradients, blur or background patterns.

## Where things live

| File | Holds |
|---|---|
| `src/styles/tokens.css` | Every raw colour, radius, shadow and font. Light first, dark overrides below. |
| `src/styles/base.css` | Element defaults, focus ring, scrollbars |
| `src/styles/components.css` | `.page`, `.panel`, `.data-table`, `.input-field`, navigation |
| `src/styles/conversation.css` | Messages and the composer |
| `src/components/` | `Button`, `Badge`, `Card`, `PageHeader`, `StatCard`, `NovaMark`, `NovaCompass`, `AgentMark`, `FilterChip`, `SegmentedControl`, `EmptyState` |

## Rules

- **Colour:** use tokens (`bg-surface`, `text-text-secondary`, `text-primary`), never hex values in JSX. Blue, sky, cyan, indigo, purple, fuchsia and pink classes resolve to neutral.
- **Status:** green is done or connected, amber needs attention, red is an error or deletion. Never use them for decoration. White text goes on `bg-danger` or `bg-success` only, not on raw `red-600` or `green-600`, which are too light in dark mode.
- **Dark mode:** tokens switch on their own, so do not add `dark:` classes. They only apply inside `.ink`, the always-dark island.
- **Type:** Space Grotesk 500 for h1, h2 and big numbers. Inter 400, 500 and 600 for the rest. Page title 30, body 14, supporting 13, metadata 12. Nothing below 11. Mono is for code, ids and endpoints.
- **Corners:** controls 5–7px, panels 8px. Full circles only for avatars and status dots.
- **Page:** `.page` > `PageHeader` > content. One primary button per view.
- **Empty lists:** use `EmptyState` with what is missing and the next step.

## Exception

The website widget keeps the colour each publisher picks. `.paper` and `.ink` isolate it from the app theme.

## Logo files

`docs/brand/` holds the logo and star as SVG and PNG. Use `on-dark` or `on-light` by background; `white` and `black` are for single-colour printing. The favicon uses a slightly thicker star so it stays clear at 16px.

# Messenger design

The [product](PRODUCT.md) is a Korean chat workspace. Let the person see the room, recipient and draft at the same time.

## Layout

- At 761px and wider, keep a collapsible 264–308px sidebar next to the room. Center the conversation and composer on the same axis. The search shortcut is Ctrl+K or ⌘K.
- At 760px and below, use separate list and room views. Provide a reachable way back. A narrow viewport must never hide the selected recipient, disclosure or send action.
- In a group, a message without a mention is a note. In a direct chat, the same text goes to the other party. Preserve that distinction in prompts and keyboard navigation.

## Visual language

Use the tokens in [style.css](web/style.css). The canvas is white, the sidebar is cool gray, and deep teal marks actions and outgoing messages. Pair state colors with text. Incoming answers use a light surface, author name and a small character from [avatars.js](web/avatars.js). Reserve the house character for the coordinator and the project mark.

Use the locally bundled Pretendard Variable font. Base body text is 15px with 1.6 line height. Use 16px for the composer, 19px for desktop room names and 24–30px for the welcome prompt. Wrap Korean at word boundaries and allow long paths to break. Keep controls together in 4–8px steps with more space between topics.

## Interaction checks

Test keyboard focus, Hangul input composition, loading and retry states, long names, empty rooms and a graph with several linked facts. Keep starter actions as editable drafts. Pair icons with accessible names, keep touch controls at least 44px high and respect reduced motion. Use fictional content for shared screenshots.

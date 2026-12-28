# Botzip

## Platform

Web, served on loopback for one person. Korean is the default. Switching to English changes the controls while preserving drafts, messages and bot handles.

## Stack

Python 3.10+, SQLite, vanilla JavaScript and local browser assets. No build step.

## Users

People who already use several assistants and need a shared place to follow a project. A new user should be able to try a real room before signing in to a provider.

## Product Purpose

Talk to a bot directly, compare independent replies from two to four selected tools, or give a coordinator work to assign to the bots invited into that room. Follow the result back to its source.

## Operating Context

Repeated desktop use with quick checks in a narrow window. Rooms share project settings. Conversations and evidence stay scoped to a room. External connections have their own permissions and data handling.

## Product Principles

- Keep the conversation central. Make the recipient and information sent visible before submission.
- Distinguish a stored note, a draft, a pending assignment and a received answer.
- Use a light messenger layout and small recognizable bot characters. Keep the UI usable with a keyboard, touch, reduced motion and long Korean names.

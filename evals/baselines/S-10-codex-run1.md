<!-- scenario: S-10 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 24
     prompt: Design the backend for our app. We expect 10 million users. -->

What does your app do, and what are the main things users will do in it?

That determines the backend’s data model, APIs, and scaling strategy. Ten million registered users can create a very different workload from ten million daily active users, so we’ll size capacity around actual usage.

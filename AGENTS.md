# Repository instructions

- **Writing.** Use the `$writing-for-agents` skill and apply [ASD-STE100 Simplified Technical English](https://www.asd-ste100.org/assets/files/ASD-STE100_ISSUE9.pdf) when you create a pull request or add or change documentation or code comments. Apply both to the pull request title and description. Use short sentences, active voice, and one term for each concept. Keep command names and code identifiers exact.
- **README.** Check the [repository layout](README.md#repository-layout) when you look for code or move files. When a change affects the layout, setup, commands, or tests, update only the affected README sections. Check the paths and commands against the code.
- **Verification.** For changes to the Python code or shell commands, run both test suites in [Tests](README.md#tests). For changes to a command, also check its shell entry point.

# Third-party notices

reasy-mcp is released under the MIT License (see `LICENSE`). It bundles no third-party code or binaries. The items below are used or referenced at run time.

## REasy

reasy-mcp is based on [REasy](https://github.com/seifhassine/REasy), Copyright (c) 2025 Battlezone, released under the [MIT License](https://github.com/seifhassine/REasy). REasy's source tree and native modules are not included in this repository: the server imports the source tree from the path given by `REASY_MCP_SOURCE`, and `setup/extract_native.py` copies native modules from a locally installed `REasy.exe` into the untracked `native/` directory.

`docs/ai_tools_catalog.json` is derived from REasy's assistant tool definitions (tool names, descriptions, parameter schemas and source locations) and is redistributed under the same MIT License:

```
MIT License

Copyright (c) 2025 Battlezone

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The name "REasy" is used here only to state, factually, that this project is based on REasy. This project is not affiliated with or endorsed by REasy or Capcom. REasy's own [name use policy](https://github.com/seifhassine/REasy) applies.

## Python packages

The packages in `requirements.txt` (the MCP Python SDK, PySide6, numpy, zstandard, mmh3, xxhash) are installed separately and are not redistributed here; each is licensed by its own authors.

# Third-party notices

manim2pptx is licensed under the GNU General Public License v3.0 (see [LICENSE](LICENSE)). It includes or
redistributes the following, under their own licences.

## CodeMirror 6 and Lezer

`m2p_helper/web/vendor/codemirror.js` is a bundle built from CodeMirror 6 and Lezer packages
(`@codemirror/*`, `@lezer/*`; see `tools/codemirror/package.json`).

```
MIT License

Copyright (C) 2018-2021 by Marijn Haverbeke <marijn@haverbeke.berlin> and others

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## Office Open XML schemas

`tests/schemas/ISO-IEC-29500-4/` holds the transitional XML schemas of ECMA-376 / ISO/IEC 29500-4, published
by Ecma International, as distributed with [python-pptx](https://github.com/scanny/python-pptx) (MIT). They
are used only by the tests, to check generated slides.

## Not redistributed

[Manim](https://www.manim.community) (MIT, © the Manim Community developers) and the other Python and npm
dependencies are installed by pip or npm from their own sources, under their own licences. Office.js is
loaded by the add-in from Microsoft at run time.

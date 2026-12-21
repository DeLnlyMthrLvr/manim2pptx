// The side panel's code editor: CodeMirror 6 with Python, wrapped around an existing <textarea>.
// The textarea stays the source of truth for the rest of the add-in: it is hidden, kept in sync both ways,
// and fires "input" on every edit, so code that reads or writes textarea.value keeps working.
// Build: npm install && npm run build  (writes m2p_helper/web/vendor/codemirror.js)
import { autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { globalCompletion, localCompletionSource, python, pythonLanguage } from "@codemirror/lang-python";
import { bracketMatching, HighlightStyle, indentOnInput, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { highlightSelectionMatches, searchKeymap } from "@codemirror/search";
import { Compartment, EditorState, Prec } from "@codemirror/state";
import { drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter, keymap, lineNumbers } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";

// colours come from CSS variables (app.css), so light and dark themes both work
const style = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.operatorKeyword, t.definitionKeyword, t.moduleKeyword], color: "var(--hl-keyword)" },
  { tag: [t.string, t.special(t.string)], color: "var(--hl-string)" },
  { tag: [t.number, t.bool, t.null], color: "var(--hl-number)" },
  { tag: [t.comment, t.lineComment], color: "var(--hl-comment)", fontStyle: "italic" },
  { tag: [t.function(t.variableName), t.function(t.propertyName), t.definition(t.function(t.variableName))], color: "var(--hl-function)" },
  { tag: [t.className, t.definition(t.className)], color: "var(--hl-class)" },
  { tag: [t.self, t.special(t.variableName)], color: "var(--hl-self)" },
  { tag: [t.propertyName], color: "var(--hl-property)" },
]);

const theme = EditorView.theme({
  "&": { fontSize: "12.5px", border: "1px solid var(--line)", borderRadius: "var(--radius)", background: "var(--panel)" },
  "&.cm-focused": { outline: "2px solid var(--accent)", outlineOffset: "-1px" },
  ".cm-scroller": { fontFamily: 'Consolas, "SF Mono", Menlo, monospace', lineHeight: "1.45" },
  ".cm-content": { caretColor: "var(--text)" },
  ".cm-gutters": { background: "var(--panel)", color: "var(--muted)", border: "none" },
  ".cm-activeLine, .cm-activeLineGutter": { background: "var(--hl-active)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": { background: "var(--hl-selection) !important" },
  ".cm-tooltip": { background: "var(--bg)", border: "1px solid var(--line)" },
});

/** Completion from a list of names that can arrive later (a function returning [{label, type}] or strings). */
function wordSource(getWords) {
  let cache = null, from = null;
  return (ctx) => {
    const w = ctx.matchBefore(/\w+/);
    if (!w && !ctx.explicit) return null;
    const list = getWords() || [];
    if (list !== from) {
      from = list;
      cache = list.map((x) => (typeof x === "string" ? { label: x, type: /^[A-Z]/.test(x) ? "class" : "function" } : x));
    }
    return cache.length ? { from: w ? w.from : ctx.pos, options: cache, validFor: /^\w*$/ } : null;
  };
}

/** Wrap `textarea` in a Python editor.
 *  opts: { words: () => names to complete, onSubmit: () => {} (Ctrl/Cmd+Enter) } */
export function attach(textarea, opts = {}) {
  const readOnly = new Compartment(), numbers = new Compartment(), height = new Compartment();
  let fromEditor = false, quiet = false, firstLine = 1;
  const view = new EditorView({
    parent: textarea.parentNode,
    state: EditorState.create({
      doc: textarea.value,
      extensions: [
        Prec.highest(keymap.of([{ key: "Mod-Enter", run: () => { if (opts.onSubmit) opts.onSubmit(); return true; } }])),
        numbers.of(lineNumbers({ formatNumber: (n) => String(n + firstLine - 1) })),
        highlightActiveLineGutter(), highlightActiveLine(), drawSelection(), history(),
        indentUnit.of("    "), EditorState.tabSize.of(4), indentOnInput(), bracketMatching(), closeBrackets(),
        highlightSelectionMatches(), python(), syntaxHighlighting(style),
        pythonLanguage.data.of({ autocomplete: localCompletionSource }),
        pythonLanguage.data.of({ autocomplete: globalCompletion }),
        opts.words ? pythonLanguage.data.of({ autocomplete: wordSource(opts.words) }) : [],
        autocompletion({ activateOnTyping: true }),
        keymap.of([indentWithTab, ...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, ...completionKeymap, ...searchKeymap]),
        readOnly.of(EditorState.readOnly.of(textarea.readOnly)),
        height.of([]),
        theme,
        EditorView.updateListener.of((u) => {
          if (!u.docChanged) return;
          textarea.value = u.state.doc.toString();
          if (quiet) return; // text loaded by the add-in, not typed
          fromEditor = true;
          textarea.dispatchEvent(new Event("input", { bubbles: true }));
          fromEditor = false;
        }),
      ],
    }),
  });
  textarea.after(view.dom);
  textarea.style.display = "none";
  view.dom.classList.add("m2p-editor");
  if (textarea.id) view.dom.dataset.for = textarea.id;

  const set = (text, silent) => {
    if (text === view.state.doc.toString()) return;
    quiet = silent;
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } });
    quiet = false;
  };
  // writes to textarea.value from elsewhere (other code, tests) reach the editor via their "input" event
  textarea.addEventListener("input", () => { if (!fromEditor) set(textarea.value, true); });

  return {
    view,
    /** Load text without it counting as an edit (no "input" event). */
    load(text) { textarea.value = text; set(text, true); },
    get: () => view.state.doc.toString(),
    setReadOnly(on) { textarea.readOnly = on; view.dispatch({ effects: readOnly.reconfigure(EditorState.readOnly.of(on)) }); },
    /** Number lines from `n`, so a slice of a file shows the file's own line numbers. */
    setFirstLine(n) { firstLine = n || 1; view.dispatch({ effects: numbers.reconfigure(lineNumbers({ formatNumber: (k) => String(k + firstLine - 1) })) }); },
    setHeight(css) { view.dispatch({ effects: height.reconfigure(EditorView.theme({ "&": { maxHeight: css }, ".cm-scroller": { overflow: "auto" } })) }); },
    focus: () => view.focus(),
  };
}

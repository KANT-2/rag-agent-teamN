const { buildSync } = require("esbuild");
const result = buildSync({
  stdin: { contents: `
    import { createElement as h } from "react";
    import { renderToStaticMarkup } from "react-dom/server";
    import { Field, TextInput, Select, TextArea, Checkbox, Radio, RadioGroup, OptionCard, OptionList, FieldSet, FieldGrid } from "./frontend/components/form.jsx";
    console.log(renderToStaticMarkup(h(FieldSet, { legend: "Inputs", disabled: true },
      h(FieldGrid, { columns: 2 },
        h(Field, { label: "Name", note: "Help", error: "Error" },
          h(TextInput, { id: "kept-id", name: "name", defaultValue: "draft", readOnly: true, maxLength: 120, "aria-describedby": "external" })),
        h(Field, { label: "Pick" }, h(Select, { name: "pick", defaultValue: "b" }, h("option", { value: "b" }, "B"))),
        h(Field, { label: "Notes" }, h(TextArea, { name: "notes", rows: 3, defaultValue: "body" }))),
      h(Checkbox, { id: "check", name: "flags", defaultChecked: true, note: "Check help" }, "Check"),
      h(RadioGroup, { direction: "vertical", "aria-label": "Mode" }, h(Radio, { name: "mode", value: "a", defaultChecked: true }, "A")),
      h(OptionList, null, h(OptionCard, { type: "checkbox", title: "Title", subtitle: "Subtitle", code: "v1", summary: "Summary", defaultChecked: true, name: "versions", value: "v1" })))));
  `, resolveDir: process.cwd(), loader: "js" },
  bundle: true, platform: "node", format: "cjs", jsx: "automatic", write: false,
});
new Function("require", result.outputFiles[0].text)(require);

// Test-only build. Production sources and web/react-app.js stay untouched.
const fs = require("node:fs");
const path = require("node:path");
const { parse } = require("@babel/parser");
const { build } = require("esbuild");
const inventory = [];
build({
  entryPoints: ["frontend/main.jsx"],
  outfile: path.join(process.env.E2E_DIR, "react-app.js"),
  bundle: true,
  jsx: "automatic",
  minify: true,
  plugins: [
    {
      name: "control-inventory",
      setup(builder) {
        builder.onLoad(
          { filter: /frontend\/.*\.jsx$/ },
          async ({ path: filename }) => {
            const source = fs.readFileSync(filename, "utf8");
            const ast = parse(source, {
              sourceType: "module",
              plugins: ["jsx"],
            });
            const edits = [];
            function walk(node) {
              if (!node || typeof node !== "object") return;
              if (
                node.type === "JSXOpeningElement" &&
                node.name.type === "JSXIdentifier"
              ) {
                const tag = node.name.name;
                const clickable = node.attributes.some(
                  (a) => a.type === "JSXAttribute" && a.name.name === "onClick",
                );
                if (
                  [
                    "button",
                    "Button",
                    "a",
                    "summary",
                    "input",
                    "select",
                    "textarea",
                    "Row",
                  ].includes(tag) ||
                  clickable
                ) {
                  const id =
                    path.relative(process.cwd(), filename) +
                    ":" +
                    node.loc.start.line;
                  edits.push([node.name.end, ` data-e2e-source="${id}"`]);
                  inventory.push({
                    id,
                    tag,
                    code: source
                      .slice(node.start, Math.min(node.end, node.start + 240))
                      .replace(/\s+/g, " "),
                  });
                }
              }
              for (const value of Object.values(node)) {
                if (Array.isArray(value)) value.forEach(walk);
                else if (value && typeof value === "object") walk(value);
              }
            }
            walk(ast);
            let contents = source;
            for (const [offset, text] of edits.sort((a, b) => b[0] - a[0]))
              contents =
                contents.slice(0, offset) + text + contents.slice(offset);
            return { contents, loader: "jsx" };
          },
        );
      },
    },
  ],
})
  .then(() =>
    fs.writeFileSync(
      path.join(process.env.E2E_DIR, "inventory.json"),
      JSON.stringify(inventory, null, 2),
    ),
  )
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });

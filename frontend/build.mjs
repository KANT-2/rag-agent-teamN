import { build, context } from "esbuild";

const options = {
  entryPoints: ["frontend/main.jsx"],
  outfile: "web/react-app.js",
  bundle: true,
  jsx: "automatic",
  minify: true,
  logLevel: "info",
};

if (process.argv.includes("--watch")) {
  await (await context(options)).watch();
} else {
  await build(options);
}

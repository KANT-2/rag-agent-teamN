// Parse JSX rather than grep: multiline attributes and expression classes count too.
const fs = require("node:fs");
const path = require("node:path");
const { parse } = require("@babel/parser");
const classes = [], violations = [], dynamic = [];
function strings(node, file, line) {
  if (!node) return;
  if (node.type === "StringLiteral") {
    for (const name of node.value.split(/\s+/).filter(Boolean)) classes.push({ file, line, name });
  } else if (node.type === "TemplateLiteral") {
    const values = (n) => {
      if (n.type === "StringLiteral") return [n.value];
      if (n.type === "ConditionalExpression") return [...values(n.consequent), ...values(n.alternate)];
      if (n.type === "LogicalExpression") return ["", ...values(n.right)];
      if (n.type === "TemplateLiteral") {
        let parts = [n.quasis[0].value.cooked];
        n.expressions.forEach((e, i) => { parts = parts.flatMap((p) => values(e).map((v) => p + v + n.quasis[i + 1].value.cooked)); });
        return parts;
      }
      return ["§"];
    };
    let variants = [node.quasis[0].value.cooked];
    node.expressions.forEach((expression, i) => {
      variants = variants.flatMap((prefix) => values(expression).map((suffix) => prefix + suffix + node.quasis[i + 1].value.cooked));
    });
    for (const variant of variants) for (const name of variant.split(/\s+/).filter(Boolean)) {
      if (!name.includes("§")) classes.push({ file, line, name });
      else if (!name.startsWith("§")) dynamic.push({ file, line, prefix: name.split("§")[0] });
    }
  } else if (node.type === "ConditionalExpression") {
    strings(node.consequent, file, line); strings(node.alternate, file, line);
  } else if (node.type === "LogicalExpression") {
    strings(node.right, file, line);
  } else if (node.type === "ArrayExpression") {
    node.elements.forEach((n) => strings(n, file, line));
  } else if (node.type === "CallExpression" && node.callee.type === "MemberExpression") {
    strings(node.callee.object, file, line);
  } else if (node.type === "CallExpression" && node.callee.name === "classes") {
    node.arguments.forEach((n) => strings(n, file, line));
  } else if (node.type === "JSXExpressionContainer") strings(node.expression, file, line);
}
function walk(node, file) {
  if (!node || typeof node !== "object") return;
  if (node.type === "JSXAttribute" && node.name.name === "className") {
    const before = classes.length;
    strings(node.value, file, node.loc.start.line);
    if (classes.slice(before).some((item) => ["field", "checkbox-label"].includes(item.name)))
      violations.push({ file, line: node.loc.start.line, kind: "legacy class" });
  }
  if (node.type === "AssignmentPattern" && node.left.name === "className") strings(node.right, file, node.loc.start.line);
  if (node.type === "JSXOpeningElement" && node.name.name === "input") {
    const type = node.attributes.find((a) => a.type === "JSXAttribute" && a.name.name === "type");
    const values = [];
    if (type?.value?.type === "StringLiteral") values.push(type.value.value);
    if (type?.value?.type === "JSXExpressionContainer") {
      const collect = (n) => { if (!n || typeof n !== "object") return; if (n.type === "StringLiteral") values.push(n.value);
        Object.values(n).forEach((v) => { if (Array.isArray(v)) v.forEach(collect); else if (v && typeof v === "object") collect(v); }); };
      collect(type.value.expression);
    }
    if (values.some((v) => ["radio", "checkbox"].includes(v))) violations.push({ file, line: node.loc.start.line, kind: "raw toggle" });
  }
  for (const value of Object.values(node)) {
    if (Array.isArray(value)) value.forEach((n) => walk(n, file));
    else if (value && typeof value === "object") walk(value, file);
  }
}
function visit(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const file = path.posix.join(directory, entry.name);
    if (entry.isDirectory()) visit(file);
    else if (/\.(jsx|js)$/.test(file)) walk(parse(fs.readFileSync(file, "utf8"), { sourceType: "module", plugins: ["jsx"] }), file);
  }
}
visit("frontend");
console.log(JSON.stringify({ classes, violations, dynamic }));

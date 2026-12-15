import { relative } from 'node:path';
import ts from 'typescript';
import { expect, test } from 'vitest';

function dependencies(source: ts.SourceFile, options: ts.CompilerOptions) {
  const files = new Set<string>();
  function visit(node: ts.Node) {
    let specifier: ts.Node | undefined;
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
      specifier = node.moduleSpecifier;
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      specifier = node.arguments[0];
    } else if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) {
      specifier = node.argument.literal;
    } else if (ts.isExternalModuleReference(node)) {
      specifier = node.expression;
    }
    if (specifier && ts.isStringLiteralLike(specifier)) {
      const { resolvedModule } = ts.resolveModuleName(
        specifier.text,
        source.fileName,
        options,
        ts.sys,
      );
      if (resolvedModule) files.add(resolvedModule.resolvedFileName);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  return files;
}

test('frontend modules have no circular imports, including type imports and re-exports', () => {
  const root = process.cwd();
  const config = ts.readConfigFile('tsconfig.json', ts.sys.readFile);
  if (config.error) throw new Error(String(config.error.messageText));
  const { fileNames, options, errors } = ts.parseJsonConfigFileContent(config.config, ts.sys, root);
  expect(errors).toEqual([]);
  expect(fileNames.length).toBeGreaterThan(0);

  const modules = new Set(fileNames);
  const complete = new Set<string>();
  const stack: string[] = [];
  function check(file: string) {
    if (complete.has(file) || !modules.has(file)) return;
    const start = stack.indexOf(file);
    if (start >= 0) {
      const cycle = [...stack.slice(start), file].map((item) => relative(root, item));
      throw new Error('Circular import: ' + cycle.join(' → '));
    }
    stack.push(file);
    const content = ts.sys.readFile(file);
    if (content === undefined) throw new Error('Cannot read ' + file);
    const source = ts.createSourceFile(file, content, ts.ScriptTarget.Latest);
    for (const child of dependencies(source, options)) check(child);
    stack.pop();
    complete.add(file);
  }
  for (const file of fileNames) check(file);
});

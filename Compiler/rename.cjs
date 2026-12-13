// Only virtual project files are visible to TypeScript. No plugins, project scripts or tsconfig execution.
const ts = require('./node_modules/typescript/lib/typescript.js');
const { files, brand, paths, packageRename } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const sources = new Map(Object.entries(files).map(([p,t]) => ['/'+p, ts.ScriptSnapshot.fromString(t)]));
const service = ts.createLanguageService({
  getCompilationSettings: () => ({allowJs:true, checkJs:true, module:ts.ModuleKind.ESNext,
    target:ts.ScriptTarget.ESNext, moduleResolution:ts.ModuleResolutionKind.Bundler, jsx:ts.JsxEmit.ReactJSX,
    noLib:true, types:[], baseUrl:'/', paths}),
  getScriptFileNames: () => Array.from(sources.keys()),
  getScriptVersion: () => '1',
  getScriptSnapshot: p => sources.get(p),
  getCurrentDirectory: () => '/',
  getDefaultLibFileName: () => 'lib.d.ts',
  fileExists: p => sources.has(p),
  readFile: p => files[p.slice(1)],
  readDirectory: () => [],
  useCaseSensitiveFileNames: () => true,
});
const program = service.getProgram();
const declarations = [], identifiers = new Set(), edits = new Map(), skipped = [], skippedDetails = [];
const upper = s => s[0].toUpperCase()+s.slice(1);
const prefix = brand.split(/[-_]+/).filter(Boolean).map(upper).join('');
const lower = prefix[0].toLowerCase()+prefix.slice(1);
let already = 0;
let renamed = 0;

function addEdit(file, start, length, text) {
  if (!edits.has(file)) edits.set(file, new Map());
  const map = edits.get(file);
  const previous = map.get(start);
  if (previous && (previous.text !== text || previous.length !== length)) {
    throw Error('Overlapping edits in ' + file);
  }
  map.set(start, { length, text });
}

function frameworkEntry(filename) {
  return /(?:^|\/)app\/(?:.*\/)?(?:route|page|layout|loading|error|not-found|template|default|sitemap|robots|manifest|opengraph-image|twitter-image|icon|apple-icon)\.[cm]?[jt]sx?$/.test(filename);
}

function skip(label, reason) {
  skipped.push(label);
  skippedDetails.push({ symbol: label, reason });
}

function packageReferences(source) {
  if (!packageRename) return;
  const { old, replacement } = packageRename;
  const filename = source.fileName.slice(1);
  for (const node of traverse(source)) {
    if (!ts.isStringLiteral(node) && !ts.isTemplateExpression(node)) continue;
    const parent = node.parent;
    if (ts.isStringLiteral(node)) {
      let moduleSpecifier = (ts.isImportDeclaration(parent) || ts.isExportDeclaration(parent))
        && parent.moduleSpecifier === node;
      moduleSpecifier ||= ts.isExternalModuleReference(parent) || ts.isLiteralTypeNode(parent)
        && ts.isImportTypeNode(parent.parent);
      if (ts.isCallExpression(parent) && parent.arguments[0] === node) {
        const callee = parent.expression.getText(source);
        moduleSpecifier ||= callee === 'import' || callee === 'require' || callee === 'require.resolve';
        // Registry tools can classify imports by their package specifier.
        moduleSpecifier ||= /^(?:spec|specifier|moduleSpecifier)\.startsWith$/.test(callee);
      }
      if (moduleSpecifier && (node.text === old || node.text.startsWith(old + '/'))) {
        const start = node.getStart(source) + 1;
        if (files[filename].slice(start, start + old.length) === old) {
          addEdit(filename, start, old.length, replacement);
        }
      }
    } else if (node.head.text.startsWith(old + '@')) {
      let argument = node;
      while (ts.isBinaryExpression(argument.parent) || ts.isParenthesizedExpression(argument.parent)) {
        argument = argument.parent;
      }
      const call = argument.parent;
      if (ts.isCallExpression(call) && call.arguments.includes(argument)
          && /^(?:\w*[Dd]ependencies|dependencies)\.(?:add|push)$/.test(call.expression.getText(source))) {
        addEdit(filename, node.getStart(source) + 1, old.length, replacement);
      }
    }
  }
}

function* traverse(node) {
  yield node;
  for (const child of node.getChildren(node.getSourceFile())) yield* traverse(child);
}
function collect(n) {
  if (ts.isIdentifier(n)) identifiers.add(n.text);
  if (n.name && ts.isIdentifier(n.name) &&
      ((ts.isFunctionDeclaration(n) && n.body) || ts.isFunctionExpression(n) ||
       (ts.isVariableDeclaration(n) && n.initializer &&
        (ts.isArrowFunction(n.initializer) || ts.isFunctionExpression(n.initializer))))) {
    declarations.push(n.name);
  }
  ts.forEachChild(n,collect);
}
for(const source of program.getSourceFiles()) if(!source.isDeclarationFile) collect(source);
for(const node of declarations){
  const old=node.text, file=node.getSourceFile(), start=node.getStart();
  const hook=/^use[A-Z]/.test(old);
  const base=hook?'use'+prefix:/^[A-Z]/.test(old)?prefix:lower;
  if(old.startsWith(base) && /^[A-Z_$0-9]/.test(old.slice(base.length))){already++;continue}
  const next=base+(hook?old.slice(3):upper(old));
  const label=file.fileName.slice(1)+':'+old;
  if (identifiers.has(next)) { skip(label, 'prefixed_name_exists'); continue; }
  const refs=service.findRenameLocations(file.fileName,start,false,false,true);
  if(!refs || !refs.some(r=>r.fileName===file.fileName && r.textSpan.start===start)){
    skip(label, 'binding_references_unresolved'); continue;;
  }
  // Keep the existing public surface, including dynamic consumers, tests and framework entry points.
  // Direct named exports expose the new binding as well as the old stable alias.
  const declaration = ts.isVariableDeclaration(node.parent) ? node.parent.parent.parent : node.parent;
  const flags = ts.getCombinedModifierFlags(declaration);
  if ((flags & ts.ModifierFlags.Export) && !(flags & ts.ModifierFlags.Default)) {
    const p=file.fileName.slice(1);
    if(!edits.has(p)) edits.set(p,new Map());
    const map=edits.get(p), pos=files[p].length;
    // Next.js special entries reserve a fixed named export surface.
    if (/(?:^|\/)route\.[jt]sx?$/.test(p) || frameworkEntry(p)) {
      const keyword = declaration.modifiers.find(m=>m.kind===ts.SyntaxKind.ExportKeyword);
      if(keyword) map.set(keyword.getStart(), {length:keyword.getWidth(),text:''});
    }
    const previous=map.get(pos)?.text || '';
    map.set(pos,{length:0,text:previous+'\nexport { '+next+' as '+old+' };\n'});
  }
  for(const r of refs){
    if(r.fileName !== file.fileName && ts.isExternalModule(file)) continue;
    const p=r.fileName.slice(1), {start,length}=r.textSpan;
    if(!Object.hasOwn(files,p) || files[p].slice(start,start+length)!==old)
      throw Error('Unverified reference '+label);
    if(!edits.has(p)) edits.set(p,new Map());
    const map=edits.get(p), text=(r.prefixText||'')+next+(r.suffixText||'');
    if(map.has(start) && map.get(start).text!==text) throw Error('Overlapping edits '+label);
    map.set(start,{text,length});
  }
  renamed++;
}
for (const source of program.getSourceFiles()) packageReferences(source);
const output=Object.create(null);
let references=0;
for(const [p,map] of edits){
  let text=files[p];
  for(const [start,edit] of [...map.entries()].sort((a,b)=>b[0]-a[0])){
    text=text.slice(0,start)+edit.text+text.slice(start+edit.length);
    if (edit.length && edit.text) references++;
  }
  if(files[p].includes('\r\n')) text=text.replace(/(?<!\r)\n/g,'\r\n');
  const parsed=ts.createSourceFile(p,text,ts.ScriptTarget.Latest);
  if(parsed.parseDiagnostics.length) throw Error('Invalid result in '+p);
  output[p]=text;
}
process.stdout.write(JSON.stringify({output,renamed,already,references,skipped,skippedDetails,total:declarations.length}));

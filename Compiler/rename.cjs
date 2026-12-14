// Only virtual project files are visible to TypeScript. No plugins, project scripts or tsconfig execution.
const ts = require('./node_modules/typescript/lib/typescript.js');
const { files, brand, paths, packageRename, configs = {} } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const sources = new Map(Object.entries(files).map(([p,t]) => ['/'+p, ts.ScriptSnapshot.fromString(t)]));
let revision=1;
const service = ts.createLanguageService({
  getCompilationSettings: () => ({allowJs:true, checkJs:true, module:ts.ModuleKind.ESNext,
    target:ts.ScriptTarget.ESNext, moduleResolution:ts.ModuleResolutionKind.Bundler, jsx:ts.JsxEmit.ReactJSX,
    noLib:true, types:[], baseUrl:'/', paths}),
  getScriptFileNames: () => Array.from(sources.keys()),
  getScriptVersion: () => String(revision),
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
    if (ts.isPropertyAssignment(node) && node.name.text === old &&
        /(?:^|\/)(?:vite|vitest)\.config\.[cm]?[jt]s$/.test(filename) &&
        ts.isCallExpression(node.initializer) &&
        /^(?:path\.)?(resolve|join)$/.test(node.initializer.expression.getText(source))) {
      addEdit(filename, node.name.getStart(source), node.name.getWidth(source), JSON.stringify(replacement));
    }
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
// One immutable compiler graph. Inventory workers only read it; rewrite workers
// stage edits against the original offsets, never against another worker's output.
const checker = program.getTypeChecker();
const imports = new Map();
const inventory = [], batches = [], reports = [];
const methods = [];
const bytes = Object.values(files).reduce((n, text) => n + Buffer.byteLength(text), 0);
const groupCount = Math.max(1, Math.ceil(bytes / 65536), Math.ceil(declarations.length / 32));
const limit = Math.max(4, Math.ceil(declarations.length / groupCount));
let weight = 0;
for (const node of declarations) {
  const cost = node.parent.getWidth();
  if (!batches.length || batches.at(-1).length >= limit || weight + cost > 49152) {
    batches.push([]);
    weight = 0;
  }
  batches.at(-1).push(node);
  weight += cost;
}
function targetOf(node) {
  const symbol = checker.getSymbolAtLocation(node);
  return symbol && (symbol.flags & ts.SymbolFlags.Alias) ? checker.getAliasedSymbol(symbol) : symbol;
}
for (const source of program.getSourceFiles()) {
  if (source.isDeclarationFile) continue;
  function scan(n) {
    if (ts.isMethodDeclaration(n) && n.body) {
      const pos = source.getLineAndCharacterOfPosition(n.name.getStart());
      const old = n.name.getText(source);
      methods.push({path:source.fileName.slice(1), line:pos.line+1, column:pos.character+1,
        old, next:old, status:'preserved', uses:[], locations:0, batch:0});
    }
    if (ts.isImportSpecifier(n)) {
      const target = targetOf(n.name);
      if (target && target.declarations) {
        if (!imports.has(target)) imports.set(target, []);
        imports.get(target).push(n);
      }
    }
    ts.forEachChild(n, scan);
  }
  scan(source);
}
function runQueue(stage, jobs, work) {
  for (const [i, batch] of jobs.entries()) {
    process.stderr.write('QUEUE '+stage+' '+(i+1)+'/'+jobs.length+'\n');
    const rows = batch.map(item => work(item, i+1));
    reports.push({stage, batch:i+1, count:rows.length,
      locations:rows.reduce((n,r)=>n+r.row.locations,0)});
    if (stage === 'inventory') inventory.push(rows);
  }
}
// IDs are local to a source snapshot. Resolve aliases, never join by spelling.
const ids = new Map(declarations.map(n=>[n.parent,n.getSourceFile().fileName.slice(1)+':'+n.getStart()]));
function contract(node) {
  const fn = ts.isVariableDeclaration(node.parent) ? node.parent.initializer : node.parent;
  const calls = new Set();
  function visit(n) {
    if (n !== fn && ts.isFunctionLike(n)) return;
    if (ts.isCallExpression(n)) {
      const expr = n.expression;
      const symbol = targetOf(ts.isPropertyAccessExpression(expr) ? expr.name : expr);
      const targets = (symbol?.declarations || []).filter(d=>ids.has(d));
      if (targets.length === 1) calls.add(ids.get(targets[0]));
    }
    ts.forEachChild(n,visit);
  }
  visit(fn);
  const signature = checker.getSignatureFromDeclaration(fn);
  return {id:ids.get(node.parent), calls:[...calls],
    signature:signature ? checker.signatureToString(signature).slice(0,240) : ''};
}
function inspect(node, batch) {
  const file = node.getSourceFile(), start = node.getStart(), old = node.text;
  const path = file.fileName.slice(1);
  const pos = file.getLineAndCharacterOfPosition(start);
  const symbol = targetOf(node);
  const row = {...contract(node), batch, path, line:pos.line+1, column:pos.character+1, old, next:old,
    locations:0, uses:[], status:'pending'};
  const unit = {node,file,start,old,row,symbol,refs:[]};
  const hook = /^use[A-Z]/.test(old);
  const base = hook ? 'use'+prefix : /^[A-Z]/.test(old) ? prefix : lower;
  if (old.startsWith(base) && /^[A-Z_$0-9]/.test(old.slice(base.length))) {
    row.status='already'; already++; return unit;
  }
  const local = service.findRenameLocations(file.fileName,start,false,false,true) || [];
  unit.refs = local.filter(r=>r.fileName===file.fileName || !ts.isExternalModule(file));
  if (!symbol || !unit.refs.some(r=>r.fileName===file.fileName && r.textSpan.start===start)) {
    row.status='binding_references_unresolved'; return unit;
  }
  const uses = new Set(unit.refs.map(r=>r.fileName.slice(1)));
  for (const spec of imports.get(symbol)||[]) {
    const importer = spec.getSourceFile();
    uses.add(importer.fileName.slice(1));
    // Public imports, explicit aliases and namespace consumers retain their API.
    if (spec.propertyName || spec.name.text!==old ||
        !spec.parent.parent.parent.moduleSpecifier.text.startsWith('.')) continue;
    const links = service.findRenameLocations(importer.fileName,spec.name.getStart(),false,false,true)||[];
    const own = links.filter(r=>r.fileName===importer.fileName);
    if (!own.some(r=>r.textSpan.start===spec.name.getStart())) continue;
    for (const r of own) {
      unit.refs.push(r.textSpan.start===spec.name.getStart() ?
        {...r,prefixText:old+' as ',suffixText:''} : r);
    }
  }
  row.uses = [...uses].sort();
  row.locations = unit.refs.length;
  unit.base=base; unit.suffix=hook?old.slice(3):upper(old);
  return unit;
}
runQueue('inventory', batches, inspect);
// Assign names centrally, so two local declarations never compete for an edit.
const counts = new Map();
for (const {old} of inventory.flat()) counts.set(old,(counts.get(old)||0)+1);
for (const unit of inventory.flat()) {
  const {row,old,base,suffix}=unit;
  if (row.status!=='pending') continue;
  const parts = row.path.split('/');
  const filename = parts.pop().split('.')[0];
  const moduleName = [parts.pop(),filename].filter(Boolean).join('-').split(/[^a-z0-9]+/i)
      .filter(Boolean).map(upper).join('');
  const stem = base + (counts.get(old)>1 ? moduleName : '') + suffix;
  let next=stem, number=2;
  while (identifiers.has(next)) next=stem+number++;
  identifiers.add(next);
  row.next=next;
}
function rewrite(unit) {
  const {node,file,old,row,refs}=unit;
  const next=row.next, label=row.path+':'+row.line+':'+old;
  if (row.status!=='pending') {
    if (row.status!=='already') skip(label,row.status);
    return unit;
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
    const p=r.fileName.slice(1), {start,length}=r.textSpan;
    if(!Object.hasOwn(files,p) || files[p].slice(start,start+length)!==old)
      throw Error('Unverified reference '+label);
    if(!edits.has(p)) edits.set(p,new Map());
    const map=edits.get(p), text=(r.prefixText||'')+next+(r.suffixText||'');
    if(map.has(start) && map.get(start).text!==text) throw Error('Overlapping edits '+label);
    map.set(start,{text,length});
  }
  row.status='renamed';
  renamed++;
  return unit;
}
runQueue('rewrite',inventory,rewrite);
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
// Rebind the transformed program. Check every staged reference against its
// declaration in the new graph, including imports through re-export barrels.
const translated = new Map();
for (const [p,map] of edits) {
  let delta=0;
  for (const [start,edit] of [...map].sort((a,b)=>a[0]-b[0])) {
    translated.set(p+':'+start, start+delta);
    delta+=edit.text.length-edit.length;
  }
  sources.set('/'+p,ts.ScriptSnapshot.fromString(output[p]));
}
// Read JSONC through TypeScript so comments and trailing commas survive.
if (packageRename) {
  const {old,replacement} = packageRename;
  for (const [p,text] of Object.entries(configs)) {
    const config = ts.parseJsonText(p,text);
    const root = config.statements[0]?.expression;
    const field = (obj,key)=>obj?.properties?.find(n=>n.name?.text===key)?.initializer;
    const aliases = field(field(root,'compilerOptions'),'paths');
    let updated = text;
    for (const prop of [...(aliases?.properties || [])].reverse()) {
      const key = prop.name?.text;
      if (key!==old && !key?.startsWith(old+'/')) continue;
      const name = replacement+key.slice(old.length);
      if (field(aliases,name)) throw Error('Duplicate alias in '+p);
      updated = updated.slice(0,prop.name.getStart(config))+JSON.stringify(name)+updated.slice(prop.name.end);
    }
    if (updated!==text) {
      if (ts.parseJsonText(p,updated).parseDiagnostics.length) throw Error('Invalid tsconfig '+p);
      output[p] = updated;
    }
  }
  for (const key of Object.keys(paths)) {
    if (key===old || key.startsWith(old+'/')) paths[replacement+key.slice(old.length)]=paths[key];
  }
}
revision++;
const checked = service.getProgram(), after = checked.getTypeChecker();
function resolveNew(p, start, offset, next) {
  const file = checked.getSourceFile('/'+p);
  const pos = translated.get(p+':'+start)+offset;
  // JSDoc links are identifiers inside trivia, not regular syntax tokens.
  const token = ts.getTouchingPropertyName(file,pos);
  if(token.text!==next) throw Error('Unexpected identifier at '+p+':'+pos+' expected '+next);
  const sym = after.getSymbolAtLocation(token);
  return sym && (sym.flags & ts.SymbolFlags.Alias) ? after.getAliasedSymbol(sym) : sym;
}
runQueue('verify',inventory,unit=>{
  const {row,refs,start}=unit;
  if(row.status!=='renamed') return unit;
  const expected=resolveNew(row.path,start,0,row.next);
  for(const r of refs) {
    const p=r.fileName.slice(1);
    const resolved=resolveNew(p,r.textSpan.start,(r.prefixText||'').length,row.next);
    if(!expected || resolved!==expected)
      throw Error('Binding mismatch '+row.path+':'+row.line+' '+row.old+' in '+p+':'+r.textSpan.start);
  }
  return unit;
});
const mapping=inventory.flat().map(unit=>unit.row);
process.stdout.write(JSON.stringify({output,renamed,already,references,skipped,skippedDetails,
  total:declarations.length,mapping,reports,bytes,methods,batches:batches.length}));

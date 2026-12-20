import { readFileSync } from 'node:fs';
import { findPackageJSON } from 'node:module';
import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

function renderWithDisplayWidth(source, render, width) {
  // Reserve one distinct single-column canvas cell for each column of a grapheme.
  const cells = new Map();
  let next = 0xe000;
  const segmenter = new Intl.Segmenter();
  const encoded = Array.from(segmenter.segment(source), ({ segment }) => {
    if (/^[\x00-\x7f]+$/.test(segment)) return segment;
    const columns = width(segment);
    if (!columns || next + columns > 0xf900) {
      throw new Error('Cannot represent the diagram labels in display columns');
    }
    const token = Array.from({ length: columns }, () => {
      while (source.includes(String.fromCharCode(next))) next++;
      if (next >= 0xf900) throw new Error('Ran out of display cells');
      return String.fromCharCode(next++);
    }).join('');
    cells.set(token[0], { token, segment });
    return token;
  }).join('');

  const canvas = render(encoded, { colorMode: 'none' });
  let output = '';
  for (let index = 0; index < canvas.length;) {
    const cell = cells.get(canvas[index]);
    if (cell) {
      if (!canvas.startsWith(cell.token, index)) {
        throw new Error('Renderer clipped a wide label');
      }
      output += cell.segment;
      index += cell.token.length;
    } else {
      if (canvas.charCodeAt(index) >= 0xe000 && canvas.charCodeAt(index) < next &&
          !source.includes(canvas[index])) {
        throw new Error('Renderer split a wide label');
      }
      output += canvas[index++];
    }
  }
  if (!output.trim()) throw new Error('Renderer returned an empty diagram');
  return output;
}

try {
  const [runtime, input, ...extra] = process.argv.slice(2);
  if (!runtime || !input || extra.length) {
    throw new Error('Usage: node render-text.mjs RUNTIME DIAGRAM.mmd');
  }
  const source = readFileSync(input === '-' ? 0 : input, 'utf8');
  const header = source.trimStart().split('\n', 1)[0].trim();
  if (!/^(?:(?:flowchart|graph)\s+(?:LR|TD|TB)\b|sequenceDiagram$)/.test(header)) {
    throw new Error('Expected a supported flowchart direction or sequence diagram');
  }
  if (/^\s*box\b/m.test(source)) {
    throw new Error('Text renderer does not preserve sequence participant boxes');
  }
  const parent = pathToFileURL(resolve(runtime, 'package.json'));
  async function loadPackage(name, version) {
    const manifest = findPackageJSON(name, parent);
    if (!manifest) throw new Error(`Missing runtime package ${name}@${version}`);
    const metadata = JSON.parse(readFileSync(manifest, 'utf8'));
    if (metadata.version !== version) {
      throw new Error(`Expected ${name}@${version}, found ${metadata.version}`);
    }
    const entry = metadata.exports['.'] ?? metadata.exports;
    return import(pathToFileURL(resolve(dirname(manifest), entry.import ?? entry.default)));
  }
  const { renderMermaidASCII } = await loadPackage('beautiful-mermaid', '1.1.3');
  const { default: stringWidth } = await loadPackage('string-width', '7.2.0');
  process.stdout.write(renderWithDisplayWidth(source, renderMermaidASCII, stringWidth) + '\n');
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}

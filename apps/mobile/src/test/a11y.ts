/**
 * F08: an accessibility audit of a rendered Jest tree (`screen.toJSON()`), for the Clear Mode screens.
 *
 * A Jest tree has no layout, so every rule is decided from the flattened props alone and **fails closed**: a node whose
 * answer cannot be decided from its props is a finding. A test that accepts one names it in its allow-list with a
 * reason. The rules:
 *
 * 1. `name`: every pressable has an accessibility role and a non-empty label or text.
 * 2. `label`: every `accessible` element has a label or text.
 * 3. `target-size` (WCAG 2.2, 2.5.8, AA, 24 px): a pressable's explicit `height` or `minHeight`, plus `hitSlop` top and
 *    bottom, is at least 24; its width is an explicit `width` or `minWidth` (plus `hitSlop`) of at least 24, `flex`
 *    or `flexGrow` of 1 or more, `alignSelf: 'stretch'`, its own horizontal padding and borders (a content-sized box is
 *    at least that wide), or the default stretch of a column parent. Otherwise its width depends on text layout, which
 *    a Jest tree does not have, so it is a finding.
 * 4. `contrast` (WCAG 1.4.6, 7:1): every text colour (its own, else the nearest text ancestor's) against its background,
 *    composited from the ancestors' background colours over the screen background. Any `opacity` below 1 on the path,
 *    an image on the path, or a colour that cannot be read is a finding. Text inside a disabled control is exempt
 *    (WCAG exempts inactive components). The tree shows the unpressed style only: pressed colours are checked on the
 *    palette in src/theme.test.ts.
 */
import { StyleSheet } from 'react-native';

import { contrast, over, parseColor, type RGBA } from '@/test/contrast';

export type Node = { type: string; props: Record<string, unknown>; children: (Node | string)[] | null };
export type Rule = 'name' | 'label' | 'target-size' | 'contrast';
export type Finding = { rule: Rule; node: string; detail: string };
export type Allowed = { rule: Rule; node: string | RegExp; reason: string };

const MIN_TARGET = 24;
const MIN_CONTRAST = 7;

type Style = Record<string, unknown>;

function flat(node: Node): Style {
  return (StyleSheet.flatten(node.props.style as never) ?? {}) as Style;
}

function isPressable(node: Node): boolean {
  const p = node.props;
  if (node.type === 'RCTSwitch' || node.type === 'AndroidSwitch') return typeof p.onChange === 'function';
  return typeof p.onClick === 'function' || typeof p.onPress === 'function' || typeof p.onResponderRelease === 'function';
}

function texts(node: Node | string): string[] {
  if (typeof node === 'string') return node.trim() ? [node.trim()] : [];
  return (node.children ?? []).flatMap(texts);
}

function label(node: Node): string {
  const value = node.props.accessibilityLabel ?? node.props['aria-label'];
  return typeof value === 'string' ? value.trim() : '';
}

/** How a finding names its node: the label, else the text inside, else the type. */
export function describeNode(node: Node): string {
  const name = label(node) || texts(node).join(' ');
  return `${node.type} "${name.slice(0, 80)}"`;
}

function slop(value: unknown, sides: ('top' | 'bottom' | 'left' | 'right')[]): number | null {
  if (value === undefined || value === null) return 0;
  if (typeof value === 'number') return value * sides.length;
  if (typeof value === 'object') {
    let total = 0;
    for (const side of sides) {
      const v = (value as Record<string, unknown>)[side];
      if (v === undefined) continue;
      if (typeof v !== 'number') return null;
      total += v;
    }
    return total;
  }
  return null;
}

function size(style: Style, keys: string[]): number | null | undefined {
  for (const key of keys) {
    const v = style[key];
    if (v === undefined) continue;
    return typeof v === 'number' ? v : null; // a percentage or 'auto' cannot be decided
  }
  return undefined;
}

/** The left plus right `padding` (or `border…Width`) a style sets, counting the shorthands; 0 for a side it does not set. */
function edges(style: Style, prefix: 'padding' | 'border', suffix = ''): number {
  const read = (key: string): number | undefined => (typeof style[key] === 'number' ? (style[key] as number) : undefined);
  const side = (name: 'Left' | 'Right', logical: 'Start' | 'End') =>
    read(`${prefix}${name}${suffix}`) ?? read(`${prefix}${logical}${suffix}`) ?? read(`${prefix}Horizontal${suffix}`) ?? read(`${prefix}${suffix}`) ?? 0;
  return side('Left', 'Start') + side('Right', 'End');
}

function targetSize(node: Node, parent: Node | null): string | null {
  const style = flat(node);
  const height = size(style, ['height', 'minHeight']);
  const vertical = slop(node.props.hitSlop, ['top', 'bottom']);
  if (height === undefined) return 'no explicit height or minHeight (sized by its content)';
  if (height === null || vertical === null) return 'height cannot be read';
  if (height + vertical < MIN_TARGET) return `height ${height} + hitSlop ${vertical} < ${MIN_TARGET}`;
  const width = size(style, ['width', 'minWidth']);
  const horizontal = slop(node.props.hitSlop, ['left', 'right']);
  if (typeof width === 'number' && horizontal !== null) return width + horizontal >= MIN_TARGET ? null : `width ${width} + hitSlop ${horizontal} < ${MIN_TARGET}`;
  const grows = (typeof style.flex === 'number' && style.flex >= 1) || (typeof style.flexGrow === 'number' && style.flexGrow >= 1);
  if (grows || style.alignSelf === 'stretch') return null;
  // A content-sized box is at least as wide as its own horizontal padding and borders.
  const inner = edges(style, 'padding') + edges(style, 'border', 'Width');
  if (horizontal !== null && inner + horizontal >= MIN_TARGET) return null;
  if (style.position === 'absolute' || (style.alignSelf !== undefined && style.alignSelf !== 'auto')) return 'width is set by its content';
  const parentStyle = parent ? flat(parent) : {};
  const column = parentStyle.flexDirection === undefined || parentStyle.flexDirection === 'column' || parentStyle.flexDirection === 'column-reverse';
  const stretches = parentStyle.alignItems === undefined || parentStyle.alignItems === 'stretch';
  if (parent && column && stretches) return null;
  return 'width is set by its content';
}

export function auditTree(tree: Node | Node[] | null, screenBackground: string): Finding[] {
  const base = parseColor(screenBackground);
  if (!base || base.a !== 1) throw new Error(`the screen background must be an opaque colour: ${screenBackground}`);
  const findings: Finding[] = [];
  const add = (rule: Rule, node: Node, detail: string) => findings.push({ rule, node: describeNode(node), detail });

  type Context = { parent: Node | null; ground: RGBA | null; groundProblem: string | null; color: string | undefined; inert: boolean; disabled: boolean };

  function visit(node: Node | string, ctx: Context) {
    if (typeof node === 'string') return;
    const style = flat(node);
    let { ground, groundProblem, inert, disabled } = ctx;
    if (typeof style.opacity === 'number' && style.opacity < 1) groundProblem ??= `opacity ${style.opacity} on the path`;
    if (node.type === 'Image' || node.type === 'ImageBackground') groundProblem ??= 'an image is behind it';
    if (style.backgroundColor !== undefined && ground) {
      const bg = parseColor(style.backgroundColor);
      if (!bg) groundProblem ??= `background ${String(style.backgroundColor)} cannot be read`;
      else if (bg.a > 0) ground = over(bg, ground);
    }
    if (node.props.pointerEvents === 'none') inert = true;
    const state = node.props.accessibilityState as { disabled?: boolean } | undefined;
    if (state?.disabled === true || node.props['aria-disabled'] === true || node.props.disabled === true) disabled = true;

    if (!inert && isPressable(node)) {
      const role = node.props.accessibilityRole ?? node.props.role;
      if (!role) add('name', node, 'no accessibilityRole');
      if (!label(node) && texts(node).length === 0) add('name', node, 'no label and no text');
      const problem = targetSize(node, ctx.parent);
      if (problem) add('target-size', node, problem);
    } else if (!inert && node.props.accessible === true && !label(node) && texts(node).length === 0) {
      add('label', node, 'accessible, with no label and no text');
    }

    let color = ctx.color;
    if (node.type === 'Text') {
      if (style.color !== undefined) color = String(style.color);
      const own = (node.children ?? []).some((child) => typeof child === 'string' && child.trim() !== '');
      if (own && !disabled) {
        const fg = parseColor(color);
        if (color === undefined) add('contrast', node, 'no text colour');
        else if (!fg) add('contrast', node, `colour ${color} cannot be read`);
        else if (groundProblem || !ground) add('contrast', node, groundProblem ?? 'no background');
        else {
          const ratio = contrast(fg.a < 1 ? over(fg, ground) : fg, ground);
          if (ratio < MIN_CONTRAST) add('contrast', node, `${ratio.toFixed(2)}:1 (${color} on rgb(${ground.r}, ${ground.g}, ${ground.b}))`);
        }
      }
    }
    for (const child of node.children ?? []) visit(child, { parent: node, ground, groundProblem, color, inert, disabled });
  }

  const roots = tree === null ? [] : Array.isArray(tree) ? tree : [tree];
  for (const root of roots) visit(root, { parent: null, ground: base, groundProblem: null, color: undefined, inert: false, disabled: false });
  return findings;
}

/** The findings no allow-list entry accepts. */
export function unexplained(findings: Finding[], allowed: Allowed[]): Finding[] {
  return findings.filter(
    (f) => !allowed.some((a) => a.rule === f.rule && (typeof a.node === 'string' ? f.node === a.node : a.node.test(f.node))),
  );
}

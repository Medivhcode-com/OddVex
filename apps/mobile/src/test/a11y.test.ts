import { auditTree, unexplained, type Node } from '@/test/a11y';

/** Seeded bad trees: each produces exactly its own finding, so the Clear Mode screen audit cannot pass by being blind. */
const BG = '#000000';
const fn = () => undefined;

function view(style: object, children: (Node | string)[] = [], props: Record<string, unknown> = {}): Node {
  return { type: 'View', props: { style, ...props }, children };
}
function text(value: string, style: object = { color: '#FFFFFF' }): Node {
  return { type: 'Text', props: { style }, children: [value] };
}
function pressable(style: object, children: (Node | string)[], props: Record<string, unknown> = {}): Node {
  return view(style, children, { accessible: true, accessibilityRole: 'button', onClick: fn, ...props });
}

describe('auditTree', () => {
  it('passes a good tree: labelled, 44 high and stretched, white on black', () => {
    const tree = view({ flex: 1 }, [pressable({ minHeight: 44 }, [text('Open')])]);
    expect(auditTree(tree, BG)).toEqual([]);
  });

  it('rule 1: a pressable with no role, and one with no label or text', () => {
    const noRole = view({}, [pressable({ minHeight: 44 }, [text('Open')], { accessibilityRole: undefined })]);
    expect(auditTree(noRole, BG).map((f) => [f.rule, f.detail])).toEqual([['name', 'no accessibilityRole']]);
    const noName = view({}, [pressable({ minHeight: 44 }, [])]);
    expect(auditTree(noName, BG).map((f) => [f.rule, f.detail])).toEqual([['name', 'no label and no text']]);
    const labelled = view({}, [pressable({ minHeight: 44 }, [], { accessibilityLabel: 'Close' })]);
    expect(auditTree(labelled, BG)).toEqual([]);
  });

  it('rule 2: an accessible element with no label', () => {
    const tree = view({}, [view({}, [], { accessible: true })]);
    expect(auditTree(tree, BG).map((f) => f.rule)).toEqual(['label']);
  });

  it('rule 3: too short, sized by its content, and saved by hitSlop', () => {
    const short = view({}, [pressable({ height: 20 }, [text('Go')])]);
    expect(auditTree(short, BG).map((f) => f.rule)).toEqual(['target-size']);
    const contentSized = view({}, [pressable({}, [text('Go')])]);
    expect(auditTree(contentSized, BG).map((f) => f.detail)).toEqual(['no explicit height or minHeight (sized by its content)']);
    const inRow = view({ flexDirection: 'row' }, [pressable({ height: 30 }, [text('Go')])]);
    expect(auditTree(inRow, BG).map((f) => f.detail)).toEqual(['width is set by its content']);
    const narrow = view({ flexDirection: 'row' }, [pressable({ height: 30, width: 16 }, [text('Go')])]);
    expect(auditTree(narrow, BG).map((f) => f.rule)).toEqual(['target-size']);
    const padded = view({ flexDirection: 'row' }, [pressable({ minHeight: 44, paddingHorizontal: 12 }, [text('Go')])]);
    expect(auditTree(padded, BG)).toEqual([]);
    const thin = view({ flexDirection: 'row' }, [pressable({ minHeight: 44, paddingHorizontal: 8, borderWidth: 1 }, [text('Go')])]);
    expect(auditTree(thin, BG).map((f) => f.detail)).toEqual(['width is set by its content']);
    const slopped = view({ flexDirection: 'row' }, [pressable({ height: 20, width: 20 }, [text('Go')], { hitSlop: 4 })]);
    expect(auditTree(slopped, BG)).toEqual([]);
  });

  it('rule 4: low contrast, opacity below 1, an image behind, and text with no colour', () => {
    expect(auditTree(view({}, [text('Dim', { color: '#555555' })]), BG).map((f) => f.rule)).toEqual(['contrast']);
    expect(auditTree(view({ opacity: 0.5 }, [text('Faded')]), BG).map((f) => f.detail)).toEqual(['opacity 0.5 on the path']);
    const image: Node = { type: 'Image', props: {}, children: [text('Over a photo')] };
    expect(auditTree(view({}, [image]), BG).map((f) => f.detail)).toEqual(['an image is behind it']);
    expect(auditTree(view({}, [text('Bare', {})]), BG).map((f) => f.detail)).toEqual(['no text colour']);
  });

  it('rule 4: composites backgrounds and inherits a parent text colour', () => {
    // White text on a white card inside a black screen fails; the card is what the text sits on.
    expect(auditTree(view({ backgroundColor: '#FFFFFF' }, [text('On white')]), BG).map((f) => f.rule)).toEqual(['contrast']);
    const nested: Node = { type: 'Text', props: { style: { color: '#FFFFFF' } }, children: [{ type: 'Text', props: { style: { fontWeight: '600' } }, children: ['inner'] }] };
    expect(auditTree(view({}, [nested]), BG)).toEqual([]);
    const disabled = view({}, [pressable({ minHeight: 44 }, [text('Off', { color: '#333333' })], { accessibilityState: { disabled: true } })]);
    expect(auditTree(disabled, BG)).toEqual([]);
  });

  it('an allow-list entry accepts only its own rule and node', () => {
    const findings = auditTree(view({}, [text('Dim', { color: '#555555' })]), BG);
    expect(unexplained(findings, [{ rule: 'contrast', node: 'Text "Dim"', reason: 'seeded' }])).toEqual([]);
    expect(unexplained(findings, [{ rule: 'name', node: 'Text "Dim"', reason: 'wrong rule' }])).toHaveLength(1);
  });

  it('refuses a screen background it cannot read', () => {
    expect(() => auditTree(view({}, []), 'rgba(0, 0, 0, 0.5)')).toThrow(/opaque/);
  });
});

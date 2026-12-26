"""Offline Tk reviewer. No model or teacher is loaded by this application."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from tkinter import Tk, TclError, StringVar, BooleanVar, Text, Toplevel, END, filedialog, messagebox, ttk
from . import review
from .dataset import read_jsonl
from .regions import profiles
from .style import ERAS


class Workstation:
    def __init__(self, root: Tk, journal: Path, *, seed=42):
        self.root, self.journal, self.seed = root, journal, seed
        self.groups = []
        self.position = 0
        self.items = []
        self.selected = [None, None]
        self.group_id = None
        self.dialect = StringVar(value='All dialects')
        self.era = StringVar(value='All eras')
        self.status = StringVar(value='pending')
        self.reviewer = StringVar()
        self.rights = StringVar(value='unverified')
        self.evidence = StringVar()
        self.note = StringVar()
        self.reason = StringVar(value='style')
        self.active = StringVar(value='A')
        self.checks = {name: BooleanVar(value=False) for name in review.CHECKS}
        self.counts = StringVar()
        self.target = StringVar()
        self.position_text = StringVar()
        self.feedback = StringVar(value='Import candidates, then review the source and alternatives.')
        self.indexes = [StringVar(), StringVar()]
        self.labels = {p['label'] + ' [' + key + ']': key for key, p in profiles().items()}
        self.label_for = {v: k for k, v in self.labels.items()}
        self._build()
        self.refresh()

    def _build(self):
        root = self.root
        root.title('Gobshite · Corpus review')
        root.geometry('1320x890')
        root.minsize(1000, 740)
        root.configure(bg='#f3f1ed')
        style = ttk.Style(root)
        if 'clam' in style.theme_names():
            style.theme_use('clam')
        style.configure('.', font=('TkDefaultFont', 10), background='#f3f1ed', foreground='#182322')
        style.configure('TFrame', background='#f3f1ed')
        style.configure('Title.TLabel', font=('TkDefaultFont', 24, 'bold'), foreground='#173f38')
        style.configure('Section.TLabel', font=('TkDefaultFont', 11, 'bold'), foreground='#173f38')
        style.configure('Muted.TLabel', foreground='#53635e')
        style.configure('Action.TButton', background='#245b4b', foreground='white', padding=7)
        style.map('Action.TButton', background=[('active', '#376e5c')], foreground=[('active', 'white')])
        style.configure('TButton', padding=5)
        outer = ttk.Frame(root, padding=(20, 12, 20, 12))
        outer.pack(fill='both', expand=True)
        heading = ttk.Frame(outer)
        heading.pack(fill='x')
        ttk.Label(heading, text='GOBSHITE', style='Title.TLabel').pack(side='left')
        ttk.Label(heading, text='  /  Corpus review', style='Section.TLabel').pack(side='left', padx=8)
        ttk.Label(heading, textvariable=self.counts, style='Muted.TLabel').pack(side='right')
        ttk.Label(outer, text='Blind comparisons · Explicit training rights · Local journal', style='Muted.TLabel').pack(anchor='w', pady=(0, 8))
        filters = ttk.Frame(outer)
        filters.pack(fill='x')
        for label, variable, choices, width in [('Dialect', self.dialect, ['All dialects', *self.labels], 34),
                ('Era', self.era, ['All eras', *ERAS], 15), ('Queue', self.status, ['pending', 'approved', 'rejected', 'all'], 10)]:
            ttk.Label(filters, text=label).pack(side='left', padx=(0, 4))
            cb = ttk.Combobox(filters, textvariable=variable, values=choices, state='readonly', width=width)
            cb.pack(side='left', padx=(0, 9))
            cb.bind('<<ComboboxSelected>>', lambda _: self.refresh())
        ttk.Button(filters, text='Import JSONL…', command=self.import_file).pack(side='right', padx=3)
        ttk.Button(filters, text='Refresh', command=self.refresh).pack(side='right', padx=3)
        priority = ttk.Frame(outer)
        priority.pack(fill='x', pady=(6, 8))
        ttk.Label(priority, text='Priority queues:').pack(side='left', padx=(0, 5))
        for label, key in [('East End Cockney', 'east-end-cockney'), ('Brighton town-boy', 'brighton-town-boy')]:
            ttk.Button(priority, text=label, command=lambda k=key: self.priority(k)).pack(side='left', padx=(0, 4))
        ttk.Button(priority, text='All dialects', command=lambda: self.priority(None)).pack(side='left')
        ttk.Label(priority, textvariable=self.position_text, style='Muted.TLabel').pack(side='right', padx=(8, 0))
        ttk.Button(priority, text='Next ›', command=lambda: self.move(1)).pack(side='right', padx=3)
        ttk.Button(priority, text='‹ Previous', command=lambda: self.move(-1)).pack(side='right')
        ttk.Separator(outer).pack(fill='x', pady=(0, 8))
        ttk.Label(outer, textvariable=self.target, style='Section.TLabel', wraplength=1240).pack(anchor='w', pady=(0, 4))
        ttk.Label(outer, text='SOURCE  /  meaning, order and structure to preserve', style='Muted.TLabel').pack(anchor='w')
        self.source = self._text(outer, height=4)
        body = ttk.Frame(outer)
        body.pack(fill='both', expand=True, pady=(8, 4))
        body.columnconfigure((0, 1), weight=1, uniform='comparison')
        body.rowconfigure(0, weight=1)
        self.texts, self.combos, self.states = [], [], []
        for i, label in enumerate(('A', 'B')):
            pane = ttk.Frame(body, padding=(0, 0, 6, 0) if i == 0 else (6, 0, 0, 0))
            pane.grid(row=0, column=i, sticky='nsew')
            top = ttk.Frame(pane); top.pack(fill='x', pady=(0, 4))
            ttk.Radiobutton(top, text='Alternative ' + label, value=label, variable=self.active, command=self.load_review_fields).pack(side='left')
            combo = ttk.Combobox(top, state='readonly', textvariable=self.indexes[i], width=16)
            combo.pack(side='right')
            combo.bind('<<ComboboxSelected>>', lambda _, n=i: self.select(n))
            self.combos.append(combo)
            state = StringVar(); self.states.append(state)
            ttk.Label(pane, textvariable=state, style='Muted.TLabel').pack(anchor='w')
            self.texts.append(self._text(pane, height=8, expand=True))
        ttk.Label(outer, text='Edit the selected alternative before approval. Teacher identity stays hidden unless you reveal provenance.', style='Muted.TLabel').pack(anchor='w')
        ttk.Separator(outer).pack(fill='x', pady=8)
        ttk.Label(outer, text='REVIEW DECISION', style='Section.TLabel').pack(anchor='w')
        form = ttk.Frame(outer); form.pack(fill='x', pady=(4, 0))
        form.columnconfigure(5, weight=1)
        ttk.Label(form, text='Reviewer').grid(row=0, column=0, sticky='w', padx=(0, 4))
        ttk.Entry(form, textvariable=self.reviewer, width=19).grid(row=0, column=1, sticky='ew', padx=(0, 10))
        ttk.Label(form, text='Training rights').grid(row=0, column=2, sticky='w', padx=(0, 4))
        ttk.Combobox(form, textvariable=self.rights, values=review.RIGHTS, state='readonly', width=22).grid(row=0, column=3, sticky='ew', padx=(0, 10))
        ttk.Label(form, text='Rights evidence').grid(row=0, column=4, sticky='w', padx=(0, 4))
        ttk.Entry(form, textvariable=self.evidence).grid(row=0, column=5, sticky='ew')
        checks = ttk.Frame(outer); checks.pack(fill='x', pady=5)
        for key, label in [('meaning', 'Meaning and facts preserved'), ('dialect_era', 'Dialect and era appropriate'), ('style_humour', 'Requested style and humour match')]:
            ttk.Checkbutton(checks, text=label, variable=self.checks[key]).pack(side='left', padx=(0, 13))
        ttk.Button(checks, text='Reveal provenance…', command=lambda: self.reveal(provenance=True)).pack(side='right')
        ttk.Button(checks, text='Full style / checks…', command=self.reveal).pack(side='right', padx=4)
        note = ttk.Frame(outer); note.pack(fill='x', pady=(0, 5))
        ttk.Label(note, text='Reject reason').pack(side='left', padx=(0, 5))
        ttk.Combobox(note, textvariable=self.reason, values=review.REASONS, state='readonly', width=13).pack(side='left', padx=(0, 8))
        ttk.Label(note, text='Review note / preference reason').pack(side='left', padx=(0, 5))
        ttk.Entry(note, textvariable=self.note).pack(side='left', fill='x', expand=True)
        actions = ttk.Frame(outer); actions.pack(fill='x', pady=(2, 5))
        ttk.Button(actions, text='Approve selected edit', style='Action.TButton', command=lambda: self.decide('approved')).pack(side='left', padx=(0, 4))
        ttk.Button(actions, text='Reject original', command=lambda: self.decide('rejected')).pack(side='left', padx=(0, 12))
        ttk.Button(actions, text='Prefer A over B', command=lambda: self.prefer(0)).pack(side='left', padx=(0, 4))
        ttk.Button(actions, text='Prefer B over A', command=lambda: self.prefer(1)).pack(side='left')
        ttk.Button(actions, text='Export training splits…', command=self.export).pack(side='right')
        ttk.Label(outer, textvariable=self.feedback, wraplength=1240, style='Muted.TLabel').pack(anchor='w', fill='x')

    def _text(self, parent, *, height, expand=False):
        frame = ttk.Frame(parent)
        frame.pack(fill='both' if expand else 'x', expand=expand)
        text = Text(frame, height=height, wrap='word', font=('TkDefaultFont', 12), bg='#ffffff',
                    fg='#182322', insertbackground='#182322', padx=12, pady=10,
                    relief='flat', borderwidth=1, highlightthickness=1, highlightbackground='#c5cec6')
        scroll = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y'); text.pack(side='left', fill='both', expand=True)
        return text

    def _set_text(self, widget, value, readonly=False):
        widget.configure(state='normal'); widget.delete('1.0', END); widget.insert('1.0', value)
        widget.configure(state='disabled' if readonly else 'normal')

    def _error(self, exc):
        self.feedback.set(str(exc))
        messagebox.showerror('Gobshite review', str(exc), parent=self.root)

    def priority(self, key):
        self.dialect.set(self.label_for[key] if key else 'All dialects')
        self.refresh()

    def update_counts(self):
        s = review.summary(self.journal)
        self.counts.set(f"{s['pending']} pending  ·  {s['approved']} approved  ·  {s['active_preferences']} preferences")

    def refresh(self):
        try:
            self.update_counts()
            self.groups = review.queue_groups(self.journal, dialect=self.labels.get(self.dialect.get()),
                                  era=None if self.era.get() == 'All eras' else self.era.get(),
                                  status=None if self.status.get() == 'all' else self.status.get())
            self.position = 0
            self.show_group(self.groups[0] if self.groups else None)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)

    def move(self, amount):
        if self.groups:
            self.position = (self.position + amount) % len(self.groups)
            self.show_group(self.groups[self.position])

    def show_group(self, group, keep=None):
        self.group_id = group
        self.items = review.entries(self.journal, group=group) if group else []
        # Seeded pseudorandom order independent of teacher/score; stable on reload.
        self.items.sort(key=lambda x: hashlib.sha256(f'{self.seed}:{x["id"]}'.encode()).digest())
        self.position_text.set(f'Group {self.position + 1} / {len(self.groups)}' if self.groups else 'Empty queue')
        raw = self.items[0]['original'] if self.items else None
        if raw:
            s = raw['style']
            extra = f" · year {s['year']}" if s['year'] else ''
            fusion = ' · fusion: ' + ', '.join(filter(None, [s['fusion_era'], s['fusion_dialect']])) if s['fusion_era'] or s['fusion_dialect'] else ''
            self.target.set(f"{self.label_for[s['dialect']].split(' [')[0]} · {s['era']}{extra} · {s['register']} · {s['authenticity']}{fusion} · silliness {s['stupidity']}/100 · vulgarity {s['vulgarity']}/100")
        else:
            self.target.set('No candidates match this queue.')
        self._set_text(self.source, raw['source'] if raw else '', readonly=True)
        labels = [f'Candidate {i+1}' for i in range(len(self.items))]
        for i, combo in enumerate(self.combos):
            combo.configure(values=labels)
            index = next((j for j, x in enumerate(self.items) if keep and x['id'] == keep[i]), i)
            self.indexes[i].set(labels[index] if index < len(labels) else '')
            self.select(i, reset=False)
        self.load_review_fields()

    def select(self, slot, reset=True):
        label = self.indexes[slot].get()
        item = self.items[int(label.split()[-1])-1] if label else None
        self.selected[slot] = item
        self._set_text(self.texts[slot], (item['decision'] or item['original'])['output'] if item else 'No second candidate yet.', readonly=item is None)
        self.states[slot].set((item['status'].upper() + ' · revision ' + str(item['decision_id'] or '—')) if item else 'Import another rewrite of the same source/style to compare.')
        if reset:
            self.active.set('AB'[slot]); self.load_review_fields()

    def current(self):
        slot = 'AB'.index(self.active.get())
        item = self.selected[slot]
        if item is None:
            raise ValueError('Select an available candidate')
        return slot, item

    def load_review_fields(self):
        item = self.selected['AB'.index(self.active.get())]
        self.rights.set((item['decision'] or item['original'])['provenance']['rights'] if item and (item['decision'] or item['original'])['provenance']['rights'] in review.RIGHTS else 'unverified')
        self.evidence.set(''); self.note.set('')
        for check in self.checks.values(): check.set(False)

    def reveal(self, provenance=False):
        try:
            slot, item = self.current()
            from .validate import validate
            from .style import Style
            raw = item['original']
            verdict = validate(raw['source'], self.texts[slot].get('1.0', 'end-1c'), Style.from_dict(raw['style']))
            dialog = Toplevel(self.root); dialog.title('Provenance and validation' if provenance else 'Style and validation'); dialog.geometry('850x650')
            text = self._text(dialog, height=20, expand=True)
            data = {'style': raw['style'], 'validation_of_current_text': verdict.to_dict()}
            if provenance:
                data.update(provenance=raw['provenance'], latest_review=item['decision'])
            self._set_text(text, json.dumps(data, ensure_ascii=False, indent=2), readonly=True)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)

    def _reload_group(self):
        keep = [x['id'] if x else None for x in self.selected]
        self.show_group(self.group_id, keep=keep)
        self.update_counts()

    def decide(self, status):
        try:
            slot, item = self.current()
            review.decide(self.journal, item['id'], status=status, reviewer=self.reviewer.get(),
                          rights=self.rights.get(), rights_note=self.evidence.get(),
                          output=self.texts[slot].get('1.0', 'end-1c') if status == 'approved' else None,
                          checks=[name for name, value in self.checks.items() if value.get()],
                          reasons=[self.reason.get()] if status == 'rejected' else [], note=self.note.get(),
                          expected_revision=item['decision_id'])
            self._reload_group(); self.feedback.set(f'Alternative {"AB"[slot]}: {status}. Decision saved; old preference labels superseded if applicable.')
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)

    def prefer(self, slot):
        try:
            a, b = self.selected[slot], self.selected[1-slot]
            if not a or not b or not a['decision'] or not b['decision']:
                raise ValueError('Review both alternatives before recording a preference')
            for i, item in enumerate(self.selected):
                if self.texts[i].get('1.0', 'end-1c') != item['decision']['output']:
                    raise ValueError('Save or discard unsaved edits before recording a preference')
            review.prefer(self.journal, a['id'], b['id'], reviewer=self.reviewer.get(), reason=self.note.get(),
                          chosen_revision=a['decision_id'], rejected_revision=b['decision_id'])
            self.update_counts(); self.feedback.set(f'Preference {"AB"[slot]} over {"AB"[1-slot]} saved.')
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)

    def import_file(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[('JSONL', '*.jsonl'), ('All files', '*')])
        if not path: return
        try:
            result = review.import_rows(self.journal, read_jsonl(Path(path)))
            self.refresh(); self.feedback.set(f"Imported {result['added']} candidates; {result['duplicates']} duplicates skipped.")
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.root, title='New export directory name (must not exist)')
        if not path: return
        try:
            result = review.export(self.journal, Path(path), seed=self.seed)
            self.feedback.set('Export complete: ' + ', '.join(f'{k}={v}' for k,v in result['counts'].items()))
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)


def run_gui(journal: Path, *, seed=42):
    review.summary(journal)  # Fail before creating a window if the journal is absent/invalid.
    try:
        root = Tk()
    except TclError as exc:
        raise RuntimeError("Tk desktop display unavailable; use review CLI commands or install Tk and open a desktop session") from exc
    Workstation(root, journal, seed=seed)
    root.mainloop()

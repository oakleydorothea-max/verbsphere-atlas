#!/usr/bin/env python3
"""
Lyrix — Extract unique words & phrases from lyrics for VerbSphere testing.

Usage:
    python3 lyrix.py lyrics/petal/                    # extract & rank
    python3 lyrix.py lyrics/petal/ --min-len 4 --top 50   # filter + limit
    python3 lyrix.py lyrics/petal/ --phrases             # also extract bigrams
"""

import re, sys, os, json
from collections import Counter
from pathlib import Path

# ── Stop words ───────────────────────────────────────────
STOP_WORDS = set("""
i me my myself we our ours ourselves you your yours yourself yourselves
he him his himself she her hers herself it its itself they them their
theirs themselves what which who whom this that these those am is are
was were be been being have has had having do does did doing a an the
and but if or because as until while of at by for with about against
between into through during before after above below to from up down
in out on off over under again further then once here there when where
why how all both each few more most other some such no nor not only
own same so than too very s t can will just don should now d ll m o
y re ve ain aren couldn didn doesn hadn hasn isn ma mightn mustn
needn shan shouldn wasn weren wouldn won would could
mm ooh ooh-ooh mm-mm ah na yeah woah oh hey uh mhm
tryna gimme wanna gonna gotta bout cause em til till
'bout 'cause
""".split())

# ── Tokenization ──────────────────────────────────────────
def tokenize(text):
    """Split into lowercase word tokens, keeping contractions together."""
    # Remove parenthetical annotations like (mm-mm), (ooh)
    text = re.sub(r'\([^)]*\)', ' ', text)
    # Split on non-alpha, keep apostrophes for contractions
    tokens = re.findall(r"[a-z']+", text.lower())
    return [t for t in tokens if len(t) > 1]

def clean_token(t):
    """Strip leading/trailing apostrophes from contractions."""
    return t.strip("'")

# ── Extraction ────────────────────────────────────────────
def extract_words(filepath, min_len=3):
    """Extract unique content words from a lyrics file."""
    text = Path(filepath).read_text(encoding='utf-8')
    tokens = tokenize(text)
    words = []
    for t in tokens:
        w = clean_token(t)
        if len(w) >= min_len and w not in STOP_WORDS:
            words.append(w)
    return words

def extract_bigrams(filepath, min_len=3):
    """Extract all bigrams from lyrics."""
    text = Path(filepath).read_text(encoding='utf-8')
    tokens = [clean_token(t) for t in tokenize(text)]
    bigrams = []
    for i in range(len(tokens)-1):
        w1, w2 = tokens[i], tokens[i+1]
        if len(w1) >= min_len and len(w2) >= min_len:
            if w1 not in STOP_WORDS or w2 not in STOP_WORDS:
                bigrams.append(f"{w1} {w2}")
    return bigrams

# ── Scoring for VerbSphere interest ───────────────────────
def verbsphere_score(word, freq, total_files):
    """Score a word's potential for etymological storytelling.
    
    Heuristics:
    - Longer words (5+ chars) → richer etymology
    - Appears in multiple songs → thematically important
    - Rarer in lyrics (not too frequent) → distinctive
    """
    score = 0
    # Length bonus: 4→1, 5→2, 6→3, 7+→4
    score += min(len(word) - 3, 4)
    # Multi-song appearance bonus
    if freq['files'] >= 3:
        score += 3
    elif freq['files'] >= 2:
        score += 1
    # Not-too-common bonus (too common = boring function word energy)
    if freq['count'] <= 3:
        score += 2
    elif freq['count'] <= 6:
        score += 1
    return score

# ── Main ──────────────────────────────────────────────────
def main():
    import argparse
    parser = argparse.ArgumentParser(description="Lyrix — extract words from lyrics for VerbSphere")
    parser.add_argument('input_dir', help='Directory containing .txt lyric files')
    parser.add_argument('--min-len', type=int, default=3, help='Minimum word length')
    parser.add_argument('--top', type=int, default=100, help='Number of top words to show')
    parser.add_argument('--phrases', action='store_true', help='Also extract bigrams')
    parser.add_argument('--output', '-o', help='Output JSON file')
    parser.add_argument('--per-song', action='store_true', help='Show per-song breakdown')
    args = parser.parse_args()

    input_path = Path(args.input_dir)
    files = sorted(input_path.glob('*.txt'))
    
    if not files:
        print(f"No .txt files found in {args.input_dir}")
        sys.exit(1)
    
    print(f"📂 Found {len(files)} lyric files\n")

    # ── Collect per-file stats ─────────────────────────────
    global_word_freq = Counter()  # word → total count
    global_file_freq = Counter()  # word → number of files
    
    for f in files:
        words = extract_words(f, args.min_len)
        unique = set(words)
        for w in unique:
            global_file_freq[w] += 1
        for w in words:
            global_word_freq[w] += 1

    # ── Rank by VerbSphere interest score ──────────────────
    scored = []
    for word, count in global_word_freq.items():
        freq_info = {'count': count, 'files': global_file_freq[word]}
        vs = verbsphere_score(word, freq_info, len(files))
        scored.append((word, freq_info, vs))
    
    scored.sort(key=lambda x: (-x[2], -x[1]['count']))
    
    # ── Output ─────────────────────────────────────────────
    print(f"{'Rank':<5} {'Word':<20} {'Score':<7} {'Freq':<6} {'In Songs':<10}")
    print("-" * 55)
    
    results = []
    for i, (word, freq, score) in enumerate(scored[:args.top], 1):
        print(f"{i:<5} {word:<20} {score:<7} {freq['count']:<6} {freq['files']}/{len(files)}")
        results.append({
            'rank': i, 'word': word,
            'frequency': freq['count'],
            'songs': freq['files'],
            'verbsphere_score': score
        })
    
    # ── Bigrams ────────────────────────────────────────────
    if args.phrases:
        print(f"\n{'─'*55}")
        print("🔗 Top Bigrams (2-word phrases)")
        print(f"{'Rank':<5} {'Phrase':<30} {'Freq':<6}")
        print("-" * 45)
        bigram_counter = Counter()
        for f in files:
            for bg in extract_bigrams(f, args.min_len):
                bigram_counter[bg] += 1
        for i, (phrase, count) in enumerate(bigram_counter.most_common(30), 1):
            print(f"{i:<5} {phrase:<30} {count:<6}")
    
    # ── Per-song breakdown ─────────────────────────────────
    if args.per_song:
        print(f"\n{'─'*55}")
        print("📋 Per-Song Word Counts")
        for f in files:
            words = extract_words(f, args.min_len)
            unique = len(set(words))
            song_name = f.stem.replace('_', ' ').title()
            print(f"  {song_name:<35} {unique:>4} unique / {len(words):>4} total")
    
    # ── Save JSON ──────────────────────────────────────────
    if args.output:
        output = {
            'source': str(input_path),
            'total_songs': len(files),
            'total_unique_words': len(global_word_freq),
            'words': results
        }
        with open(args.output, 'w') as f:
            json.dump(output, f, indent=2)
        print(f"\n💾 Saved to {args.output}")
    
    print(f"\n✅ {len(global_word_freq)} unique content words extracted from {len(files)} songs")

if __name__ == '__main__':
    main()

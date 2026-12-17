"""Reproducible diagnostic sampling and binary equivalence evaluation."""
import argparse
from pathlib import Path
import pandas as pd
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support


def sample(source, output):
    df = pd.read_csv(source, keep_default_na=False)
    uncertain = df[df.status == 'uncertain'].sort_values('combined_score', ascending=False)
    n = len(uncertain)
    groups = [('candidate', df[df.status.isin(['candidate', 'accepted'])], 10),
              ('rejected', df[df.status == 'rejected'], 10),
              ('high', uncertain.iloc[:n//3], 30),
              ('medium', uncertain.iloc[n//3:2*n//3], 25),
              ('low', uncertain.iloc[2*n//3:], 25)]
    parts = []
    for name, pool, count in groups:
        part = pool.sample(n=min(count, len(pool)), random_state=42).copy()
        part['stratum'] = name
        parts.append(part)
    selected = pd.concat(parts).sample(frac=1, random_state=42).reset_index(drop=True)
    selected.insert(0, 'pair_id', range(1, len(selected)+1))
    selected.to_csv(output / 'evaluation_key.csv', index=False)
    selected[['pair_id','concept_a','concept_b']].assign(gold_label='', notes='').to_csv(output / 'evaluation_labels.csv', index=False)
    print(selected.stratum.value_counts().to_string())


def evaluate(output):
    key = pd.read_csv(output / 'evaluation_key.csv')
    labels = pd.read_csv(output / 'evaluation_labels.csv', keep_default_na=False)
    if labels.pair_id.duplicated().any() or set(labels.pair_id) != set(key.pair_id):
        raise ValueError('Pair IDs must match the evaluation key exactly.')
    df = key.drop(columns=['gold_label'], errors='ignore').merge(labels[['pair_id','gold_label']], on='pair_id', validate='one_to_one')
    df.gold_label = df.gold_label.str.strip().str.lower()
    if not df.gold_label.isin(['same','related','different']).all():
        raise ValueError('Label every pair same, related or different before evaluation.')
    y = df.gold_label.eq('same')
    pred = df.status.isin(['candidate','accepted'])
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[False,True]).ravel()
    p,r,f,_ = precision_recall_fscore_support(y,pred,average='binary',zero_division=0)
    print(f'TP={tp} FP={fp} FN={fn} TN={tn}')
    print(f'Precision={p:.4f} Recall={r:.4f} F1={f:.4f}')
    print(f'False merge proportion={fp/(tp+fp):.4f}' if tp+fp else 'False merge proportion undefined')
    df['predicted_same'] = pred
    df['correct'] = y == pred
    df.to_csv(output / 'evaluation_results.csv', index=False)
    print('Metrics apply only to this diagnostic sample; no actual merges performed.')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--evaluate', action='store_true')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.evaluate:
        evaluate(args.out)
    else:
        if not args.source: parser.error('--source is required for sampling')
        if (args.out / 'evaluation_labels.csv').exists(): parser.error('Output labels already exist; choose a new output folder to avoid overwriting annotations.')
        sample(args.source, args.out)

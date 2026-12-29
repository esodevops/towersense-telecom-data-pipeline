import os
from collections import Counter
from math import log

from . import bedrock
from .examples import examples

# A small naive Bayes model. Count the words used for each set of labels.
counts = {}
vocabulary = set()
for phrase, category, sentiment, urgency in examples:
    labels = (category, sentiment, urgency)
    if labels not in counts:
        counts[labels] = Counter()
    words = phrase.lower().split()
    counts[labels].update(words)
    vocabulary.update(words)


def mask(text):
    # Remove the generated name and phone suffix. Keep only known words.
    message = text.split(" - ")[0]
    safe_words = []
    for word in message.lower().split():
        if word in vocabulary:
            safe_words.append(word)
    return " ".join(safe_words)


def predict(message):
    # Add one to each count so an unseen word never has zero probability.
    best_score = float("-inf")
    best_labels = ("unknown", "unknown", "review")
    for labels, words in counts.items():
        total = sum(words.values()) + len(vocabulary)
        score = 0
        for word in message.split():
            score += log((words[word] + 1) / total)
        if score > best_score:
            best_score = score
            best_labels = labels
    return best_labels


def classify(rows):
    model = os.getenv("BEDROCK_MODEL")
    remaining = min(300, int(os.getenv("AI_LIMIT", "0")))
    if model and remaining > 0:
        client = bedrock.bedrock_client()

    results = []
    for row in rows:
        message = mask(row.complaint_text)
        if not message:
            labels = ("unknown", "unknown", "review")
            method = "manual"
        elif model and remaining > 0:
            labels = bedrock.ask_bedrock(client, model, message)
            remaining -= 1
            method = "bedrock"
        else:
            labels = predict(message)
            method = "local"
        category, sentiment, urgency = labels
        results.append((row.complaint_id, category, sentiment, urgency, method))
    return results

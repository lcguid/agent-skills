// review-room: the rating scales of a question card's options. This file is the one place that says what
// each scale measures and what each score from 1 to 5 means on it (its anchor words). The page shows these
// words next to each rating; Claude reads this file and rates each option against the same words.
// The keys are the keys of "ratings" in a round. On every scale, 5 is best.
window.REVIEW_ROOM_SCALES = [
  { key: 'user_experience', name: 'Easy to use',
    measures: 'How easy and pleasant the result is for the people who use it.',
    anchors: ['painful to use', 'awkward', 'acceptable', 'easy', 'effortless'] },
  { key: 'correctness', name: 'Gets it right',
    measures: 'How fully and reliably the option does the right thing, edge cases included.',
    anchors: ['often wrong', 'misses important cases', 'right, with known gaps', 'right, with a small gap',
              'no known gaps'] },
  { key: 'risk', name: 'Safe to do',
    measures: 'How unlikely the option is to cause harm, and how easy it is to undo.',
    anchors: ['likely harm, hard to undo', 'real risk', 'some risk, can be undone', 'low risk',
              'safe and easy to undo'] },
  { key: 'cost', name: 'Cheap to build',
    measures: 'How little effort it takes to build and to keep working.',
    anchors: ['very expensive', 'expensive', 'moderate', 'cheap', 'almost free'] }
];

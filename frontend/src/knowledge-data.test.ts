import { expect, test } from "vitest";
import { glossary, quizzes, tools, trackNames } from "./knowledge-data";

test("the glossary and tool list are populated and unique", () => {
  expect(glossary.length).toBeGreaterThanOrEqual(18);
  expect(new Set(glossary.map(([term]) => term)).size).toBe(glossary.length);
  expect(tools.length).toBeGreaterThanOrEqual(8);
});

test("there are at least four learning tracks with unique names", () => {
  expect(trackNames.length).toBeGreaterThanOrEqual(4);
  expect(new Set(trackNames).size).toBe(trackNames.length);
});

test("every track has at least seven questions with four options and a valid correct index", () => {
  for (const name of trackNames) {
    const questions = quizzes[name];
    expect(questions.length, name).toBeGreaterThanOrEqual(7);
    for (const question of questions) {
      expect(question.options).toHaveLength(4);
      expect(question.correct).toBeGreaterThanOrEqual(0);
      expect(question.correct).toBeLessThan(question.options.length);
      expect(question.explanation.length).toBeGreaterThan(20);
    }
  }
});

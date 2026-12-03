import { describe, expect, it } from "vitest";
import { firstTrack } from "./Quiz";
import { quizzes, trackNames } from "./knowledge-data";

describe("Check My Understanding", () => {
  it("opens on the first learning track", () => {
    expect(firstTrack).toBe(trackNames[0]);
    expect(quizzes[firstTrack].length).toBeGreaterThanOrEqual(7);
  });

  it("gives every track its own question set", () => {
    const prompts = trackNames.map((name) => quizzes[name][0].prompt);
    expect(new Set(prompts).size).toBe(prompts.length);
  });
});

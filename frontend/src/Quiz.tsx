import { useState } from "react";
import { CheckCircle2, GraduationCap, RotateCcw } from "lucide-react";
import { quizzes, trackNames } from "./knowledge-data";

export { trackNames };
export const firstTrack = trackNames[0];
const letters = ["A", "B", "C", "D", "E"];

export default function Quiz() {
  const [category, setCategory] = useState<string>(firstTrack);
  const [answers, setAnswers] = useState<Record<number, number>>({});
  const [submitted, setSubmitted] = useState(false);
  const questions = quizzes[category];
  const score = questions.filter((question, index) => answers[index] === question.correct).length;
  const reset = () => {
    setAnswers({});
    setSubmitted(false);
  };
  const complete = Object.keys(answers).length === questions.length;

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">LEARN / APPLY / VERIFY</span>
        <h1>Check My Understanding</h1>
        <p>{trackNames.length} learning tracks, seven questions each. Answer every question, then check.</p>
      </div>
      <div className="tabs" aria-label="Quiz tracks">
        {trackNames.map((name) => (
          <button key={name} className={category === name ? "selected" : ""} aria-pressed={category === name}
            onClick={() => { setCategory(name); reset(); }}>{name}</button>
        ))}
      </div>
      {submitted && (
        <div className="quiz-score" role="status">
          <GraduationCap size={32} />
          <div>
            <h2>{score} / {questions.length} correct</h2>
            <p>Review the explanations, then try another track.</p>
          </div>
          <button className="secondary" onClick={reset}><RotateCcw size={15} /> Try again</button>
        </div>
      )}
      <div className="question-list">
        {questions.map((question, index) => (
          <article className="card question" key={`${category}-${index}`}>
            <span className="eyebrow">QUESTION {String(index + 1).padStart(2, "0")}</span>
            <h3>{question.prompt}</h3>
            <div className="answers">
              {question.options.map((option, optionIndex) => (
                <button key={option} disabled={submitted} aria-pressed={answers[index] === optionIndex}
                  className={`${answers[index] === optionIndex ? "chosen" : ""} ${submitted && optionIndex === question.correct ? "correct" : ""}`}
                  onClick={() => setAnswers({ ...answers, [index]: optionIndex })}>
                  <span>{letters[optionIndex]}</span>{option}
                  {submitted && optionIndex === question.correct && <CheckCircle2 size={16} />}
                </button>
              ))}
            </div>
            {submitted && <p className="explanation">{question.explanation}</p>}
          </article>
        ))}
      </div>
      {!submitted && (
        <button className="primary" disabled={!complete} onClick={() => setSubmitted(true)}>
          Check all {questions.length} answers
        </button>
      )}
    </section>
  );
}

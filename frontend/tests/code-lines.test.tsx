import { render } from "@testing-library/react";
import { expect, test } from "vitest";
import { CodeLines } from "@/components/workspace/code-panel";

test("marks the requested range with real line numbers", () => {
  const { container } = render(
    <CodeLines content={"a\nb\nc\nd"} firstLine={10} mark={[11, 12]} cited={false} truncated={false} />,
  );
  const marked = [...container.querySelectorAll("tr[data-marked]")].map((row) => row.textContent);
  expect(marked).toEqual(["11b", "12c"]);
});

test("cited lines use the evidence color", () => {
  const { container } = render(<CodeLines content={"x"} firstLine={1} mark={[1, 1]} cited truncated={false} />);
  expect(container.querySelector("tr[data-marked]")?.className).toContain("bg-evidence");
});

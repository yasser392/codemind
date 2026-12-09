import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { AnswerText } from "@/components/workspace/answer-text";
import { readEvents, type Citation, type ChatEvent } from "@/lib/api";

const citation: Citation = { id: "S1", path: "src/a.py", start_line: 3, end_line: 9, symbol: "f" };

function stream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
      controller.close();
    },
  });
}

test("server events are parsed even when split across chunks", async () => {
  const events: ChatEvent[] = [];
  const body = stream([
    'event: token\ndata: {"text": "Hel',
    'lo"}\n\nevent: replace\ndata: {}\n\n',
    'event: final\ndata: {"answer": "Hi [S1]", "citations": []}\n\nevent: error\ndata: {"code": "x", "message": "y"}\n\n',
  ]);
  for await (const event of readEvents(body)) events.push(event);
  expect(events.map((e) => e.kind)).toEqual(["token", "replace", "final", "error"]);
  expect(events[0]).toEqual({ kind: "token", text: "Hello" });
});

test("citations become buttons that open the cited lines", () => {
  const onCite = vi.fn();
  render(<AnswerText text={"It signs the value [S1]."} citations={[citation]} onCite={onCite} />);
  fireEvent.click(screen.getByRole("button", { name: "S1" }));
  expect(onCite).toHaveBeenCalledWith(citation);
});

test("unknown citation ids, raw HTML and images are not rendered", () => {
  const { container } = render(
    <AnswerText
      text={'Fine [S1] and [S7]. <img src="https://evil.example/x.png"> ![t](https://evil.example/y.png) <script>alert(1)</script>'}
      citations={[citation]}
      onCite={() => {}}
    />,
  );
  expect(screen.queryByRole("button", { name: "S7" })).not.toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();
  expect(container.querySelector("script")).toBeNull();
  expect(container.textContent).not.toContain("S7");
});

test("external links show where they go", () => {
  render(<AnswerText text={"See [the docs](https://docs.example.com/page)."} citations={[]} onCite={() => {}} />);
  expect(screen.getByRole("link")).toHaveTextContent("(docs.example.com)");
  expect(screen.getByRole("link")).toHaveAttribute("rel", "noopener noreferrer nofollow");
});

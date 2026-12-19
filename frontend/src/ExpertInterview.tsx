import { useRef, useState, type FormEvent } from "react";
import { post } from "./api";
import { randomId } from "./domain";
import type { Item } from "./types";
import { ErrorLine, Modal } from "./ui";

const example =
  "请创建一个月报核对智能体。它负责复算明细和合计，标出差异及原文位置，最后输出一份问题清单。";

export default function ExpertInterview({
  onClose,
  onSaved,
}: {
  onClose: () => void;
  onSaved: (agent: Item) => void;
}) {
  const [text, setText] = useState(example);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<{ text: string; id: string } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const prompt = text.trim();
    if (request.current?.text !== prompt)
      request.current = { text: prompt, id: randomId() };
    setBusy(true);
    setError("");
    try {
      const saved = await post("/v2/expert-design/create", {
        prompt,
        idempotency_key: request.current.id,
      });
      onSaved(saved);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title="对话创建智能体"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <form className="expert-interview" onSubmit={submit}>
        <label>
          描述智能体的职责和预期交付
          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            maxLength={5000}
            rows={6}
            required
            disabled={busy}
          />
        </label>
        {error && <ErrorLine>{error}</ErrorLine>}
        <div className="expert-interview-actions">
          <button
            className="primary"
            type="submit"
            disabled={busy || text.trim().length < 5}
          >
            {busy ? "正在创建…" : "发送并创建"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

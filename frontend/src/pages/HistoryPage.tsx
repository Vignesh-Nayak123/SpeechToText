import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, formatDate, formatDuration, type Transcription, type TranscriptionPage } from "../api";
import Modal from "../components/Modal";

const PAGE_SIZE = 10;

type Dialog =
  | { kind: "add" }
  | { kind: "view"; item: Transcription }
  | { kind: "edit"; item: Transcription }
  | { kind: "delete"; ids: number[] }
  | null;

export default function HistoryPage() {
  const [data, setData] = useState<TranscriptionPage | null>(null);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState(""); // debounced search
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [dialog, setDialog] = useState<Dialog>(null);

  // Debounce the search box.
  useEffect(() => {
    const id = window.setTimeout(() => {
      setQuery(search.trim());
      setPage(1);
    }, 300);
    return () => window.clearTimeout(id);
  }, [search]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await api.list(page, PAGE_SIZE, query);
      // If the last item of a page was deleted, step back a page.
      if (result.items.length === 0 && page > 1) setPage(page - 1);
      else setData(result);
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [page, query]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const items = data?.items ?? [];
  const allSelected = items.length > 0 && items.every((i) => selected.has(i.id));

  const toggle = (id: number) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      items.forEach((i) => (allSelected ? next.delete(i.id) : next.add(i.id)));
      return next;
    });

  const closeDialog = useCallback(() => setDialog(null), []);

  const afterChange = async () => {
    setDialog(null);
    await load();
  };

  return (
    <section className="card">
      <div className="toolbar">
        <input
          className="input search"
          type="search"
          placeholder="Search transcriptions…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search transcriptions"
        />
        <div className="toolbar-actions">
          {selected.size > 0 && (
            <button className="btn btn-danger" onClick={() => setDialog({ kind: "delete", ids: [...selected] })}>
              Delete selected ({selected.size})
            </button>
          )}
          <button className="btn btn-primary" onClick={() => setDialog({ kind: "add" })}>+ Add transcription</button>
        </div>
      </div>

      {error && <div className="alert error" role="alert">{error}</div>}

      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th className="col-check">
                <input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Select all on this page" />
              </th>
              <th className="col-id">#</th>
              <th>Text</th>
              <th className="col-lang">Lang</th>
              <th className="col-dur">Duration</th>
              <th className="col-date">Created</th>
              <th className="col-actions" aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className={selected.has(item.id) ? "selected" : ""}>
                <td className="col-check">
                  <input type="checkbox" checked={selected.has(item.id)} onChange={() => toggle(item.id)} aria-label={`Select #${item.id}`} />
                </td>
                <td className="col-id">{item.id}</td>
                <td className="col-text">
                  <button className="link" onClick={() => setDialog({ kind: "view", item })} title="View details">
                    {item.text}
                  </button>
                </td>
                <td className="col-lang">{item.language ?? "—"}</td>
                <td className="col-dur">{formatDuration(item.duration_seconds)}</td>
                <td className="col-date">{formatDate(item.created_at)}</td>
                <td className="col-actions">
                  <button className="btn btn-small" onClick={() => setDialog({ kind: "edit", item })}>Edit</button>
                  <button className="btn btn-small btn-ghost-danger" onClick={() => setDialog({ kind: "delete", ids: [item.id] })}>Delete</button>
                </td>
              </tr>
            ))}
            {!loading && items.length === 0 && (
              <tr>
                <td colSpan={7} className="empty">{query ? "No transcriptions match your search." : "No transcriptions yet. Record one on the Live page or add one manually."}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="pagination">
        <span>{data ? `${data.total} total` : loading ? "Loading…" : ""}</span>
        <div>
          <button className="btn btn-small" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
          <span className="page-num">Page {page} of {totalPages}</span>
          <button className="btn btn-small" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>Next ›</button>
        </div>
      </div>

      {dialog?.kind === "add" && <EditDialog onClose={closeDialog} onSaved={afterChange} />}
      {dialog?.kind === "edit" && <EditDialog item={dialog.item} onClose={closeDialog} onSaved={afterChange} />}
      {dialog?.kind === "view" && (
        <DetailDialog item={dialog.item} onClose={closeDialog} onEdit={() => setDialog({ kind: "edit", item: dialog.item })} />
      )}
      {dialog?.kind === "delete" && (
        <DeleteDialog
          ids={dialog.ids}
          onClose={closeDialog}
          onDeleted={async () => {
            setSelected((prev) => new Set([...prev].filter((id) => !dialog.ids.includes(id))));
            await afterChange();
          }}
        />
      )}
    </section>
  );
}

function EditDialog({ item, onClose, onSaved }: { item?: Transcription; onClose: () => void; onSaved: () => Promise<void> }) {
  const [text, setText] = useState(item?.text ?? "");
  const [language, setLanguage] = useState(item?.language ?? "");
  const [duration, setDuration] = useState(item?.duration_seconds?.toString() ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) {
      setError("Text is required.");
      return;
    }
    const body = {
      text: text.trim(),
      language: language.trim() || null,
      duration_seconds: duration.trim() ? Number(duration) : null,
    };
    setSaving(true);
    try {
      if (item) await api.update(item.id, body);
      else await api.create(body);
      await onSaved();
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <Modal
      title={item ? `Edit transcription #${item.id}` : "Add transcription"}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" type="submit" form="edit-form" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
        </>
      }
    >
      <form id="edit-form" className="form" onSubmit={submit}>
        <label>
          Text
          <textarea className="input" rows={6} value={text} onChange={(e) => setText(e.target.value)} autoFocus required />
        </label>
        <div className="form-row">
          <label>
            Language
            <input className="input" value={language} maxLength={16} placeholder="e.g. hi, en" onChange={(e) => setLanguage(e.target.value)} />
          </label>
          <label>
            Duration (seconds)
            <input className="input" type="number" min="0" step="0.1" value={duration} onChange={(e) => setDuration(e.target.value)} />
          </label>
        </div>
        {error && <div className="alert error">{error}</div>}
      </form>
    </Modal>
  );
}

function DetailDialog({ item, onClose, onEdit }: { item: Transcription; onClose: () => void; onEdit: () => void }) {
  return (
    <Modal
      title={`Transcription #${item.id}`}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={() => void navigator.clipboard?.writeText(item.text)}>Copy text</button>
          <button className="btn btn-primary" onClick={onEdit}>Edit</button>
        </>
      }
    >
      <p className="detail-text">{item.text}</p>
      <dl className="detail-grid">
        <dt>Language</dt><dd>{item.language ?? "—"}</dd>
        <dt>Duration</dt><dd>{formatDuration(item.duration_seconds)}</dd>
        <dt>Created</dt><dd>{formatDate(item.created_at)}</dd>
        <dt>Updated</dt><dd>{formatDate(item.updated_at)}</dd>
      </dl>
    </Modal>
  );
}

function DeleteDialog({ ids, onClose, onDeleted }: { ids: number[]; onClose: () => void; onDeleted: () => Promise<void> }) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const confirm = async () => {
    setDeleting(true);
    try {
      if (ids.length === 1) await api.remove(ids[0]);
      else await api.bulkDelete(ids);
      await onDeleted();
    } catch (err) {
      setError((err as Error).message);
      setDeleting(false);
    }
  };

  return (
    <Modal
      title="Delete transcription"
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-danger" onClick={confirm} disabled={deleting}>{deleting ? "Deleting…" : "Delete"}</button>
        </>
      }
    >
      <p>{ids.length === 1 ? `Delete transcription #${ids[0]}?` : `Delete ${ids.length} transcriptions?`} This cannot be undone.</p>
      {error && <div className="alert error">{error}</div>}
    </Modal>
  );
}

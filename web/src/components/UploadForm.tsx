/*
 * Kind: component
 * Purpose: upload a new input workbook (planners and approvers). Shows the validation result of the stored file, or the refusal
 *          message from the API. Viewers see why the form is not available.
 * Used by: InputsScreen.
 */
import { useState, type FormEvent } from 'react';
import { api } from '../api/endpoints';
import type { UploadResult } from '../api/types';
import { useAuth } from '../hooks/useAuth';
import { baseName } from '../lib/format';
import { roleLabel } from '../lib/labels';
import { XButton, XCard, XInput, useToast } from '../ui';
import { ValidationView } from './ValidationView';

export function UploadForm({ onUploaded }: { onUploaded: (path: string) => void }) {
  const { user, can } = useAuth();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [fieldKey, setFieldKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);

  if (!can('upload_input')) {
    return (
      <XCard title="Upload an input">
        <p data-testid="upload-not-allowed">Your role ({roleLabel(user?.role)}) cannot upload inputs. Ask a planner or an approver.</p>
      </XCard>
    );
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setRefusal(null);
    setResult(null);
    const res = await api.uploadInput(file);
    setBusy(false);
    if (res.error || !res.data) {
      const message = res.error?.message ?? 'The upload failed.';
      setRefusal(message);
      toast.error(message);
      return;
    }
    setResult(res.data);
    setFile(null);
    setFieldKey((k) => k + 1);
    toast.success(`Saved as ${baseName(res.data.path)}.`);
    onUploaded(res.data.path);
  };

  return (
    <XCard title="Upload an input">
      <form onSubmit={(e) => void submit(e)}>
        <XInput
          key={fieldKey}
          type="file"
          label="Input workbook (.xlsx)"
          accept=".xlsx"
          hint="The file is checked as soon as it is stored. A file that is not an input workbook is refused."
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          data-testid="upload-file"
        />
        <XButton type="submit" loading={busy} disabled={!file} data-testid="upload-submit">
          Upload and check
        </XButton>
      </form>
      {refusal ? (
        <p className="inline-error" role="alert" data-testid="upload-refusal">
          Upload refused: {refusal}
        </p>
      ) : null}
      {result ? (
        <div data-testid="upload-result">
          <h3>Stored as {baseName(result.path)}</h3>
          <ValidationView result={result.validation} />
        </div>
      ) : null}
    </XCard>
  );
}

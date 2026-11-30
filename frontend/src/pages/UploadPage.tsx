import { CheckCircle2, CloudUpload, ListChecks, ScanText } from "lucide-react";
import { PageContainer, PageHeader } from "../components/layout/Page";
import { Card } from "../components/common/primitives";
import { UploadPanel } from "../components/cheque/UploadPanel";
import { PIPELINE } from "../format";

export default function UploadPage() {
  return (
    <PageContainer>
      <PageHeader eyebrow="New submission" title="Upload cheque" description="Submit one cheque image. Validation runs immediately and you can follow each stage live." />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_320px]">
        <UploadPanel />
        <div className="space-y-4">
          <Card title="What happens next" icon={ListChecks}>
            <ol className="space-y-3">
              {PIPELINE.map((s, i) => (
                <li key={s.key} className="flex gap-3">
                  <span className="tabular flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-line bg-sunken text-[11px] font-semibold text-fg-muted">{i + 1}</span>
                  <div><p className="text-[13px] font-medium text-fg">{s.label}</p><p className="text-xs text-fg-muted">{s.desc}</p></div>
                </li>
              ))}
            </ol>
          </Card>
          <Card title="For the best reading" icon={ScanText}>
            <ul className="space-y-2 text-[13px] text-fg-muted">
              {["Capture the whole cheque, flat and evenly lit.", "Avoid glare across the amount and signature.", "Rotate the image upright before submitting.", "Phone images cannot verify UV, watermark or magnetic MICR ink."].map((t) => (
                <li key={t} className="flex gap-2"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-accent-text" />{t}</li>
              ))}
            </ul>
          </Card>
          <p className="flex items-start gap-2 px-1 text-xs text-fg-subtle"><CloudUpload className="h-4 w-4 shrink-0" />Uploads are rate-limited by the server; if you see "too many uploads", wait a moment.</p>
        </div>
      </div>
    </PageContainer>
  );
}

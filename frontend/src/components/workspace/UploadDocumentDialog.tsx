import { useState } from "react"
import { FileUp, LoaderCircle } from "lucide-react"
import { useMutation } from "@tanstack/react-query"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { documents, errorText, type Visibility } from "./api"

export function UploadDocumentDialog({
  admin,
  open,
  onOpenChange,
  onUploaded,
}: {
  admin: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  onUploaded: (id: string) => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const [visibility, setVisibility] = useState<Visibility>("private")
  const upload = useMutation({
    mutationFn: (selected: File) =>
      documents.upload(selected, admin ? visibility : "private"),
    onSuccess: (task) => {
      onUploaded(task.document_id)
      onOpenChange(false)
      setFile(null)
      setVisibility("private")
    },
  })
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (upload.isPending) return
        if (!next) {
          setFile(null)
          setVisibility("private")
          upload.reset()
        }
        onOpenChange(next)
      }}
    >
      <DialogContent className="ws-dialog">
        <DialogHeader>
          <DialogTitle>上传文档</DialogTitle>
          <DialogDescription>
            上传 PDF、DOCX 或 Markdown。文档会在后台处理并建立索引。
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (file) upload.mutate(file)
          }}
        >
          <label className="ws-file-drop">
            <FileUp size={27} />
            <strong>{file?.name || "选择本地文件"}</strong>
            <span>PDF、DOCX、MD</span>
            <input
              aria-label="选择本地文件"
              type="file"
              accept=".pdf,.docx,.md,.markdown"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              disabled={upload.isPending}
            />
          </label>
          {admin && (
            <label className="ws-form-field">
              目标知识库
              <select
                value={visibility}
                onChange={(e) =>
                  setVisibility(
                    e.target.value === "public" ? "public" : "private",
                  )
                }
              >
                <option value="private">私人知识库</option>
                <option value="public">公共知识库</option>
              </select>
            </label>
          )}
          {upload.error && (
            <p role="alert" className="ws-error">
              {errorText(upload.error)}
            </p>
          )}
          <div className="ws-dialog-actions">
            <button
              type="button"
              className="ws-subtle"
              disabled={upload.isPending}
              onClick={() => onOpenChange(false)}
            >
              取消
            </button>
            <button
              type="submit"
              className="ws-primary"
              disabled={!file || upload.isPending}
            >
              {upload.isPending && (
                <LoaderCircle className="ws-spin" size={16} />
              )}{" "}
              {upload.isPending ? "正在上传" : "上传文档"}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

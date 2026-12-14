import { useRef, useEffect } from "react";
export default function Confirm({ title, children, accept, onConfirm, onClose, destructive = false }) {
  const dialog = useRef();
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);
  return <dialog
    ref={dialog}
    onCancel={onClose}
    aria-labelledby="confirm-title"
    className="m-auto max-w-md rounded-2xl p-6 shadow-xl backdrop:bg-slate-950/40"
  ><h2 id="confirm-title" className="text-xl font-semibold">{title}</h2><div className="mt-2 break-words text-sm leading-6 text-slate-600">{children}</div><div className="mt-6 flex justify-end gap-2"><button className="secondary" onClick={onClose}>Cancel</button><button className={destructive ? "destructive" : "primary"} onClick={() => {
    onClose();
    onConfirm();
  }}>{accept}</button></div></dialog>;
}

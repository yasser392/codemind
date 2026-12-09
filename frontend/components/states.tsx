import { Button } from "@/components/ui/button";

export function Loading({ label }: { label: string }) {
  return (
    <p role="status" className="py-6 text-muted">
      {label}
    </p>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="my-4 border-l-2 border-danger py-1 pl-4">
      <p className="text-danger">{message}</p>
      {onRetry ? (
        <Button variant="outline" size="sm" className="mt-3" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="py-6 text-muted">{children}</p>;
}

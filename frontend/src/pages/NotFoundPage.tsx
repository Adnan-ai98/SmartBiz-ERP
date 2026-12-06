import { Link } from 'react-router'

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-md py-16 text-center">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-muted-foreground">That page doesn't exist or has moved.</p>
      <Link to="/" className="mt-4 inline-block text-sm text-primary hover:underline">
        Back to dashboard
      </Link>
    </div>
  )
}

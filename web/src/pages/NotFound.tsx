import { Link } from "react-router";

export function NotFound() {
  return (
    <section className="max-w-prose">
      <h1>There's no page here</h1>
      <p className="mt-3 text-ink-2">
        <Link to="/" className="link">
          Go to the list of attacks
        </Link>
      </p>
    </section>
  );
}

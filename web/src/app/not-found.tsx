import Link from "next/link";

export default function NotFound() {
  return (
    <div className="py-16 text-center">
      <p className="label">404</p>
      <h1 className="mt-2 text-2xl font-semibold">That match isn't on the board.</h1>
      <Link href="/" className="mt-4 inline-block text-a">← Upcoming matches</Link>
    </div>
  );
}

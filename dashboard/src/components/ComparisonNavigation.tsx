import Link from "next/link";
import styles from "./ComparisonNavigation.module.css";

export function ComparisonNavigation({ section }: { section: "repairs" | "reviews" }) {
  return (
    <nav className={styles.navigation} aria-label="Comparison type">
      <Link href="/compare" aria-current={section === "repairs" ? "page" : undefined}>Repair runs</Link>
      <Link href="/compare/reviews" aria-current={section === "reviews" ? "page" : undefined}>PR reviews</Link>
    </nav>
  );
}

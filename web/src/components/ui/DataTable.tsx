import type { ReactNode } from "react";

type Column<T> = {
  label: string;
  cell: (row: T) => ReactNode;
  numeric?: boolean;
};

export function DataTable<T>({
  label,
  rows,
  rowKey,
  columns: [first, ...rest],
}: {
  label: string;
  rows: T[];
  rowKey: (row: T) => string;
  columns: [Column<T>, ...Column<T>[]];
}) {
  return (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users need to scroll wide tables.
    <section className="table-scroll" aria-label={label} tabIndex={0}>
      <table className="data-table">
        <caption className="sr-only">{label}</caption>
        <thead>
          <tr>
            {[first, ...rest].map(({ label, numeric }) => (
              <th key={label} scope="col" className={numeric ? "numeric" : ""}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              <th scope="row">{first.cell(row)}</th>
              {rest.map(({ label, numeric, cell }) => (
                <td key={label} className={numeric ? "numeric" : ""}>
                  {cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

import logoLockupDark from "../../assets/brand/logo-lockup-dark.svg";
import logoLockupLight from "../../assets/brand/logo-lockup-light.svg";

export function BrandLogo({ className }: { className?: string }) {
  return (
    <p className={className ? `brand ${className}` : "brand"}>
      <picture className="brand-logo">
        <source media="(prefers-color-scheme: dark)" srcSet={logoLockupDark} />
        <img src={logoLockupLight} alt="Plott" width={83} height={28} />
      </picture>
      <span className="brand-tag">Telemetry</span>
    </p>
  );
}

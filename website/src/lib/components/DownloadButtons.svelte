<script lang="ts">
  import AppleIcon from "~icons/simple-icons/apple";
  import AndroidIcon from "~icons/simple-icons/android";
  import LinuxIcon from "~icons/devicon-plain/linux";
  import ChevronDownIcon from "~icons/heroicons/chevron-down-solid";
  import PhoneIcon from "~icons/heroicons/device-phone-mobile-solid";
  import WindowsIcon from "./WindowsIcon.svelte";
  import { ANDROID_INSTALL_URL, linuxArchitectures, releaseAsset } from "#lib/content/downloads.ts";

  const componentId = $props.id();
  const linuxPanelId = `${componentId}-linux-downloads`;
  let linuxOpen = $state(false);
  let hovered = $state(false);
  let showDropdown = $derived(linuxOpen || hovered);

  function hoverDisclosure(node: HTMLElement) {
    const update = (event: PointerEvent) => {
      if (event.pointerType === 'mouse') hovered = event.type === 'pointerenter';
    };
    node.addEventListener('pointerenter', update);
    node.addEventListener('pointerleave', update);
    return {
      destroy() {
        node.removeEventListener('pointerenter', update);
        node.removeEventListener('pointerleave', update);
      },
    };
  }
</script>

<svelte:window onclick={() => { linuxOpen = false; }} />

<div class="download-buttons">
  <a href={ANDROID_INSTALL_URL} class="android-button">
    <AndroidIcon />
    Android and Android TV via F-Droid
  </a>

  <div class="desktop-buttons">
    <div class="linux-control" use:hoverDisclosure>
      <button
        type="button"
        onclick={(e) => { e.stopPropagation(); linuxOpen = !linuxOpen; }}
        aria-expanded={showDropdown}
        aria-controls={linuxPanelId}
        class="desktop-button linux-button"
        class:active={showDropdown}
      >
        <LinuxIcon />
        Linux
        <span class="chevron" class:open={showDropdown}>
          <ChevronDownIcon />
        </span>
      </button>

      <div
        id={linuxPanelId}
        class="linux-popup"
        class:open={showDropdown}
        aria-hidden={!showDropdown}
        inert={!showDropdown}
      >
        <div class="linux-menu">
          {#each linuxArchitectures as arch, i}
            {#if i > 0}
              <div class="linux-separator" aria-hidden="true"></div>
            {/if}
            <div class="linux-arch-label">{arch.label}</div>
            {#each arch.formats as format}
              <a href={format.url} onclick={() => { linuxOpen = false; }} class="linux-menu-item">
                {format.label}
              </a>
            {/each}
          {/each}
        </div>
      </div>
    </div>

    <a
      href={releaseAsset("plezy-windows-installer.exe")}
      class="desktop-button"
    >
      <WindowsIcon />
      Windows
    </a>

    <div class="apple-buttons">
      <a href={releaseAsset("plezy-macos.dmg")} class="desktop-button">
        <AppleIcon />
        macOS
      </a>

      <a href="https://github.com/OpenMediaClient/plezy/blob/main/README.md#ios-and-apple-tv" class="desktop-button">
        <PhoneIcon />
        iOS / Apple TV
      </a>
    </div>
  </div>
</div>

<style>
  .download-buttons {
    container-type: inline-size;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }

  .desktop-buttons {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .apple-buttons {
    display: flex;
    gap: inherit;
  }

  .android-button,
  .desktop-button {
    display: inline-flex;
    min-height: 2.875rem;
    align-items: center;
    justify-content: center;
    gap: 0.625rem;
    border-radius: var(--radius-pill);
    padding-inline: 1rem;
    font-size: 0.8125rem;
    font-weight: 700;
    line-height: 1;
    transition:
      border-radius var(--motion-expressive) var(--ease-standard),
      color var(--motion-fast) var(--ease-standard),
      background-color var(--motion-fast) var(--ease-standard);
  }

  .android-button {
    color: var(--color-on-primary);
    background: var(--color-text);
  }

  .android-button:hover,
  .android-button:focus-visible {
    border-radius: var(--radius-md);
    background: #fff;
  }

  .android-button :global(svg) {
    width: 1.125rem;
    height: 1.125rem;
  }

  .desktop-button {
    color: var(--color-text-muted);
    background: var(--color-surface-highest);
  }

  .desktop-button:hover,
  .desktop-button:focus-visible,
  .linux-button.active {
    color: var(--color-text);
    background: var(--color-surface-hover);
  }

  .desktop-button:hover,
  .desktop-button:focus-visible {
    border-radius: var(--radius-md);
  }

  .desktop-button :global(svg) {
    width: 0.9375rem;
    height: 0.9375rem;
  }

  .linux-control {
    position: relative;
  }

  .chevron {
    width: 0.75rem;
    height: 0.75rem;
    transition: transform var(--motion-normal) var(--ease-standard);
  }

  .chevron.open {
    transform: rotate(180deg);
  }

  .chevron :global(svg) {
    width: 0.75rem;
    height: 0.75rem;
  }

  .linux-popup {
    position: absolute;
    bottom: 100%;
    inset-inline-start: 0;
    z-index: 10;
    width: min(16rem, calc(100vw - 2rem));
    /* Keep the gap between the button and the menu inside the hover area. */
    padding-block-end: 0.5rem;
    visibility: hidden;
    transition: visibility var(--motion-normal) var(--ease-standard);
  }

  .linux-popup.open {
    visibility: visible;
  }

  .linux-menu {
    overflow: hidden;
    border-radius: var(--radius-lg);
    padding: 0.375rem;
    background: var(--color-surface-highest);
    opacity: 0;
    transform: translateY(0.5rem);
    transition:
      opacity var(--motion-normal) var(--ease-standard),
      transform var(--motion-normal) var(--ease-standard);
  }

  .linux-popup.open .linux-menu {
    opacity: 1;
    transform: translateY(0);
  }

  .linux-separator {
    height: var(--group-gap);
    margin-block: 0.375rem;
    background: var(--color-border);
  }

  .linux-arch-label {
    padding: 0.625rem 0.75rem 0.375rem;
    color: var(--color-text-subtle);
    font-family: var(--font-utility);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }

  .linux-menu-item {
    display: block;
    border-radius: var(--radius-md);
    padding: 0.625rem 0.75rem;
    color: var(--color-text-muted);
    font-size: 0.8125rem;
    font-weight: 600;
    line-height: 1.25rem;
    transition:
      color var(--motion-fast) var(--ease-standard),
      background-color var(--motion-fast) var(--ease-standard);
  }

  .linux-menu-item:hover,
  .linux-menu-item:focus-visible {
    color: var(--color-text);
    background: rgb(237 237 237 / 0.12);
  }

  @container (max-width: 32rem) {
    .desktop-button {
      gap: 0.375rem;
      padding-inline: 0.625rem;
    }
  }

  @media (max-width: 460px) {
    .android-button,
    .desktop-button,
    .apple-buttons {
      flex: 1 1 auto;
    }
  }
</style>

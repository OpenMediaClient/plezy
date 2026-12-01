<script lang="ts">
  import { resolve } from '$app/paths';
  import Logo from '#lib/components/Logo.svelte';
  import PageMetadata from '#lib/components/PageMetadata.svelte';
  import { RPM_INSTALL_URL, releaseAsset } from '#lib/content/downloads.ts';

  const title = 'Plezy RPM repository';
  const description = 'Install and update Plezy on Fedora and compatible RPM-based distributions.';
  const available = import.meta.env.VITE_RPM_REPO_AVAILABLE === 'true';
</script>

<PageMetadata {title} {description} url={RPM_INSTALL_URL} />

<main class="centered-page">
  <div class="centered-card">
    <span class="card-logo"><Logo /></span>
    <h1>{title}</h1>
    <p>{description}</p>

    {#if available}
      <p>Open the signed RPM in your software installer. Installing it also enables the Plezy repository for future updates.</p>
      <div class="rpm-downloads">
        <a class="btn-pill" href={releaseAsset('plezy-linux-x64.rpm')}>Download x64 RPM</a>
        <a class="btn-pill" href={releaseAsset('plezy-linux-arm64.rpm')}>Download ARM64 RPM</a>
      </div>
      <p><a href={`${RPM_INSTALL_URL}plezy.repo`}>Repository configuration</a> · <a href={`${RPM_INSTALL_URL}RPM-GPG-KEY-plezy`}>Public signing key</a></p>
    {:else}
      <p>The repository will be available after the first RPM release is published.</p>
    {/if}

    <a href={resolve('/')}>Back to Plezy</a>
  </div>
</main>

<style>
  p {
    margin-block: 1rem;
    color: var(--color-text-muted);
  }

  .rpm-downloads {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 0.75rem;
  }
</style>

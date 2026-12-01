# Package the resolved release bundle without stripping or rewriting its binaries.
%global debug_package %{nil}
%global __os_install_post %{nil}
%global _rpmformat 4
%global _binary_payload w6.xzdio

Name:           io.github.openmediaclient.plezy
Version:        %{plezy_version}
Release:        1
Summary:        A modern Plex and Jellyfin client
License:        GPL-3.0-only
URL:            https://github.com/OpenMediaClient/plezy
Vendor:         OpenMediaClient
ExclusiveArch:  x86_64 aarch64
# The staged libraries and verified host requirements come from the same bundle
# used for the other Linux packages.
AutoReqProv:    no
Requires:       bash, coreutils
Requires:       %{plezy_requires}
# Ensure legacy RPMs are removed
Provides:       plezy = %{version}-%{release}
Obsoletes:      plezy <= 2.26.0

%description
Plezy is a Plex and Jellyfin client for watching and managing your media.

%install
mkdir -p "%{buildroot}"
cp -a "%{plezy_stagedir}/." "%{buildroot}/"

%files
%defattr(-,root,root,-)
%license %{_licensedir}/%{name}/LICENSE
/opt/plezy/
%{_bindir}/plezy
%{_datadir}/applications/%{name}.desktop
%{_datadir}/metainfo/%{name}.metainfo.xml
%{_datadir}/icons/hicolor/*/apps/%{name}.png
%config %{_sysconfdir}/yum.repos.d/plezy.repo
%{_sysconfdir}/pki/rpm-gpg/RPM-GPG-KEY-plezy

%changelog
* Tue Dec 01 2026 OpenMediaClient <rpm@openmediaclient.github.io> - 3.0.0-1
- Build and sign Plezy RPMs with the official update repository configured.

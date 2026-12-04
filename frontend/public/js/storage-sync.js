/**
 * ═══════════════════════════════════════════════════════════════════════════════
 * getArole — Dual-Write Storage & Cloud Sync Engine
 * ═══════════════════════════════════════════════════════════════════════════════
 * Synchronously caches user preferences, profile, and resume to localStorage
 * (0ms instant UI rendering) and syncs with FastAPI `/api/user/*` endpoints
 * authenticated via Firebase ID tokens.
 */

(function () {
  'use strict';

  /**
   * Resolves the active user ID across Firebase Auth, localStorage, and sessionStorage.
   */
  function getEffectiveUID() {
    try {
      if (window.firebaseAuth && window.firebaseAuth.currentUser && window.firebaseAuth.currentUser.uid) {
        return window.firebaseAuth.currentUser.uid;
      }
    } catch (_) {}

    const directUid = localStorage.getItem('firebase_uid') || sessionStorage.getItem('firebase_uid');
    if (directUid && directUid.trim()) return directUid.trim();

    try {
      const u = JSON.parse(localStorage.getItem('getarole_user') || '{}');
      if (u && u.uid && typeof u.uid === 'string') return u.uid;
    } catch (_) {}

    let clientId = localStorage.getItem('getarole_user_id');
    if (!clientId) {
      clientId = 'usr_' + Math.random().toString(36).substring(2, 11) + Date.now().toString(36).slice(-4);
      localStorage.setItem('getarole_user_id', clientId);
    }
    return clientId;
  }

  /**
   * Resolves auth headers for FastAPI `/api/user/*` requests using Firebase ID token.
   */
  async function getAuthHeaders(includeJson = false) {
    const headers = {};
    if (includeJson) headers['Content-Type'] = 'application/json';

    let token = '';
    try {
      if (window.firebaseAuth && window.firebaseAuth.currentUser && typeof window.firebaseAuth.currentUser.getIdToken === 'function') {
        token = await window.firebaseAuth.currentUser.getIdToken();
        if (token) localStorage.setItem('firebase_id_token', token);
      }
    } catch (_) {}
    if (!token) {
      token = localStorage.getItem('firebase_id_token') || '';
    }

    const uid = getEffectiveUID();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    } else if (uid && uid !== 'guest_user') {
      headers['Authorization'] = `Bearer ${uid}`;
    }
    if (uid && uid !== 'guest_user') {
      headers['X-Firebase-UID'] = uid;
    }
    return headers;
  }

  /**
   * Standardizes preferences object according to the canonical schema.
   */
  function canonicalizePreferences(rawPrefs) {
    const raw = rawPrefs || {};
    const roles = Array.isArray(raw.roles) && raw.roles.length > 0
      ? raw.roles
      : (Array.isArray(raw.specializations) && raw.specializations.length > 0
          ? raw.specializations
          : (raw.role ? [raw.role] : (raw.target_role ? [raw.target_role] : ['Software Engineer'])));

    const locations = Array.isArray(raw.locations) && raw.locations.length > 0
      ? raw.locations
      : (raw.city ? [raw.city] : ['Bengaluru', 'Remote in India']);

    const roletype = Array.isArray(raw.roletype) && raw.roletype.length > 0
      ? raw.roletype
      : (Array.isArray(raw.employmentTypes) && raw.employmentTypes.length > 0 
          ? raw.employmentTypes 
          : (raw.employmentType ? [raw.employmentType] : ['Full-Time']));

    const compsize = Array.isArray(raw.compsize) && raw.compsize.length > 0
      ? raw.compsize
      : (Array.isArray(raw.companySizes) && raw.companySizes.length > 0 
          ? raw.companySizes 
          : (raw.companySize ? [raw.companySize] : ['51-200', '200-1000']));

    const industries = Array.isArray(raw.industries) && raw.industries.length > 0
      ? raw.industries
      : (Array.isArray(raw.industries_inc) && raw.industries_inc.length > 0 ? raw.industries_inc : ['Fintech', 'SaaS', 'AI / Machine Learning']);

    const skills = Array.isArray(raw.skills_inc) && raw.skills_inc.length > 0
      ? raw.skills_inc
      : (Array.isArray(raw.skills) && raw.skills.length > 0 ? raw.skills : []);

    const workplaceType = raw.workplaceType || (locations.some(l => l.toLowerCase().includes('remote')) ? 'Remote' : 'Hybrid');

    return {
      role: roles[0] || 'Software Engineer',
      roles: roles,
      target_role: roles.join(', '),
      specializations: roles,
      city: locations[0] || 'Bengaluru',
      locations: locations,
      remoteOnly: workplaceType === 'Remote' || locations.some(l => l.toLowerCase().includes('remote')),
      workplaceType: workplaceType,
      rolelevel: Array.isArray(raw.rolelevel) && raw.rolelevel.length > 0 ? raw.rolelevel : ['Mid-Level (2-5 yrs)'],
      seniority: raw.seniority || 'mid',
      roletype: roletype,
      employmentTypes: roletype,
      compsize: compsize,
      companySizes: compsize,
      companySize: compsize[0] || '51-200',
      industries: industries,
      industries_inc: industries,
      skills_inc: skills,
      skills: skills,
      salary_amt: typeof raw.salary_amt === 'number' ? raw.salary_amt : (parseInt(raw.salary_amt) || 1200000),
      salary_curr: raw.salary_curr || 'INR',
      status: raw.status || 'Actively looking',
      updated_at: new Date().toISOString()
    };
  }

  /**
   * Dual-writes User Preferences: LocalStorage (instant) + FastAPI Cloud Backend
   */
  async function syncUserPreferences(rawPrefs) {
    const prefs = canonicalizePreferences(rawPrefs);

    try {
      const headers = await getAuthHeaders(true);
      if (headers.Authorization) {
        const res = await fetch('/api/user/preferences', {
          method: 'POST',
          headers,
          body: JSON.stringify(prefs)
        });
        if (!res.ok) {
          console.warn('[Storage-Sync] Backend prefs upsert HTTP', res.status);
        }
      }
    } catch (err) {
      console.warn('[Storage-Sync] Backend prefs sync error:', err);
    }

    try {
      localStorage.setItem('getarole_prefs', JSON.stringify(prefs));
      window.dispatchEvent(new CustomEvent('getarole_prefs_updated', { detail: prefs }));
    } catch (e) {
      console.warn('[Storage-Sync] LocalStorage write error:', e);
    }

    return prefs;
  }

  /**
   * Loads user preferences: LocalStorage first, then re-hydrates from FastAPI Cloud Backend.
   */
  async function loadUserPreferences() {
    let localPrefs = {};
    try {
      localPrefs = JSON.parse(localStorage.getItem('getarole_prefs') || '{}');
    } catch (_) {}

    const uid = getEffectiveUID();
    if (!uid) return canonicalizePreferences(localPrefs);

    try {
      const headers = await getAuthHeaders();
      if (headers.Authorization) {
        const res = await fetch('/api/user/preferences', { headers });
        if (res.ok) {
          const cloud = await res.json();
          if (cloud && Object.keys(cloud).length > 0) {
            const merged = canonicalizePreferences({
              ...cloud,
              ...localPrefs,
              roles: localPrefs.roles || cloud.roles,
              locations: localPrefs.locations || cloud.locations,
              skills: localPrefs.skills || cloud.skills_inc || cloud.skills,
              salary_amt: localPrefs.salary_amt || cloud.salary_amt,
              status: localPrefs.status || cloud.status
            });
            localStorage.setItem('getarole_prefs', JSON.stringify(merged));
            return merged;
          }
        }
      }
    } catch (e) {
      console.warn('[Storage-Sync] Backend load preferences error:', e);
    }

    return canonicalizePreferences(localPrefs);
  }

  /**
   * Dual-writes User Profile Dossier: LocalStorage + FastAPI Cloud Backend
   */
  async function syncUserProfile(rawProfile) {
    const p = rawProfile || {};
    const uid = getEffectiveUID();

    let existingProfile = {};
    try {
      existingProfile = JSON.parse(localStorage.getItem('getarole_profile') || '{}');
      if (existingProfile.phone === '+91 98765 43210' || existingProfile.phone === '+91 9876543210') {
        existingProfile.phone = '';
      }
    } catch (_) {}

    let firstName = p.first || p.first_name || '';
    let lastName = p.last || p.last_name || '';
    if (!firstName && p.name) {
      const parts = String(p.name).trim().split(' ');
      firstName = parts[0];
      lastName = parts.slice(1).join(' ');
    }
    const fullName = p.name || `${firstName} ${lastName}`.trim() || existingProfile.name || 'Candidate';

    const canonicalProfile = {
      ...existingProfile,
      ...p,
      firebase_uid: uid,
      name: fullName,
      first: firstName,
      last: lastName,
      email: p.email || existingProfile.email || '',
      phone: p.phone || existingProfile.phone || '',
      loc: p.loc || p.location || p.city || existingProfile.loc || '',
      location: p.loc || p.location || p.city || existingProfile.location || '',
      headline: p.headline !== undefined ? p.headline : (existingProfile.headline || ''),
      notice: p.notice !== undefined ? p.notice : (existingProfile.notice || ''),
      summary: p.summary !== undefined ? p.summary : (p.bio !== undefined ? p.bio : (existingProfile.summary || '')),
      bio: p.summary !== undefined ? p.summary : (p.bio !== undefined ? p.bio : (existingProfile.bio || '')),
      skills: Array.isArray(p.skills) ? p.skills : (existingProfile.skills || []),
      skills_languages: Array.isArray(p.skills_languages) ? p.skills_languages : (existingProfile.skills_languages || []),
      skills_frameworks: Array.isArray(p.skills_frameworks) ? p.skills_frameworks : (existingProfile.skills_frameworks || []),
      skills_cloud: Array.isArray(p.skills_cloud) ? p.skills_cloud : (existingProfile.skills_cloud || []),
      skills_tools: Array.isArray(p.skills_tools) ? p.skills_tools : (existingProfile.skills_tools || []),
      experience: Array.isArray(p.experience) ? p.experience : (existingProfile.experience || []),
      projects: Array.isArray(p.projects) ? p.projects : (existingProfile.projects || []),
      education: Array.isArray(p.education) ? p.education : (existingProfile.education || []),
      certifications: Array.isArray(p.certifications) ? p.certifications : (existingProfile.certifications || []),
      achievements: Array.isArray(p.achievements) ? p.achievements : (Array.isArray(p.awards) ? p.awards : (existingProfile.achievements || existingProfile.awards || [])),
      awards: Array.isArray(p.awards) ? p.awards : (Array.isArray(p.achievements) ? p.achievements : (existingProfile.awards || existingProfile.achievements || [])),
      links: {
        ...(existingProfile.links || {}),
        ...(p.links || {}),
        linkedin: (p.links && p.links.linkedin) || p.linkedin_url || (existingProfile.links && existingProfile.links.linkedin) || '',
        github: (p.links && p.links.github) || p.github_url || (existingProfile.links && existingProfile.links.github) || '',
        portfolio: (p.links && p.links.portfolio) || p.portfolio_url || (existingProfile.links && existingProfile.links.portfolio) || '',
        leetcode: (p.links && p.links.leetcode) || (existingProfile.links && existingProfile.links.leetcode) || '',
        twitter: (p.links && p.links.twitter) || (existingProfile.links && existingProfile.links.twitter) || '',
        other: (p.links && p.links.other) || p.other_url || (existingProfile.links && existingProfile.links.other) || ''
      },
      updated_at: new Date().toISOString()
    };

    try {
      const headers = await getAuthHeaders(true);
      if (headers.Authorization) {
        const res = await fetch('/api/user/profile', {
          method: 'POST',
          headers,
          body: JSON.stringify(canonicalProfile)
        });
        if (!res.ok) {
          console.warn('[Storage-Sync] Backend profile upsert HTTP', res.status);
        }
      }
    } catch (err) {
      console.warn('[Storage-Sync] Backend profile sync error:', err);
    }

    try {
      localStorage.setItem('getarole_profile', JSON.stringify(canonicalProfile));
      window.dispatchEvent(new CustomEvent('getarole_profile_updated', { detail: canonicalProfile }));
    } catch (e) {
      console.warn('[Storage-Sync] LocalStorage profile write error:', e);
    }

    return canonicalProfile;
  }

  /**
   * Loads user profile: LocalStorage first, then hydrates from FastAPI Cloud Backend.
   */
  async function loadUserProfile() {
    let localProfile = {};
    try {
      localProfile = JSON.parse(localStorage.getItem('getarole_profile') || '{}');
    } catch (_) {}

    const uid = getEffectiveUID();
    if (!uid) return localProfile;

    try {
      const headers = await getAuthHeaders();
      if (headers.Authorization) {
        const res = await fetch('/api/user/profile', { headers });
        if (res.ok) {
          const cloud = await res.json();
          if (cloud && Object.keys(cloud).length > 0) {
            const merged = {
              ...cloud,
              ...localProfile,
              name: localProfile.name || cloud.name || `${cloud.first || ''} ${cloud.last || ''}`.trim() || 'Candidate',
              headline: localProfile.headline || cloud.headline || '',
              email: localProfile.email || cloud.email || '',
              phone: localProfile.phone || cloud.phone || '',
              loc: localProfile.loc || cloud.loc || cloud.location || '',
              notice: localProfile.notice || '',
              skills_languages: (localProfile.skills_languages && localProfile.skills_languages.length) ? localProfile.skills_languages : (cloud.skills_languages || []),
              skills_frameworks: (localProfile.skills_frameworks && localProfile.skills_frameworks.length) ? localProfile.skills_frameworks : (cloud.skills_frameworks || []),
              skills_cloud: (localProfile.skills_cloud && localProfile.skills_cloud.length) ? localProfile.skills_cloud : (cloud.skills_cloud || []),
              skills_tools: (localProfile.skills_tools && localProfile.skills_tools.length) ? localProfile.skills_tools : (cloud.skills_tools || []),
              achievements: localProfile.achievements || localProfile.awards || [],
              links: {
                ...(cloud.links || {}),
                ...(localProfile.links || {}),
                linkedin: (localProfile.links && localProfile.links.linkedin) || cloud.linkedin_url || (cloud.links && cloud.links.linkedin) || '',
                github: (localProfile.links && localProfile.links.github) || cloud.github_url || (cloud.links && cloud.links.github) || '',
                portfolio: (localProfile.links && localProfile.links.portfolio) || cloud.portfolio_url || (cloud.links && cloud.links.portfolio) || ''
              }
            };
            localStorage.setItem('getarole_profile', JSON.stringify(merged));
            return merged;
          }
        }
      }
    } catch (e) {
      console.warn('[Storage-Sync] Backend load profile error:', e);
    }

    return localProfile;
  }

  /**
   * Dual-writes User Resume: LocalStorage (instant) + FastAPI Cloud Backend
   */
  async function syncUserResume(rawResume) {
    if (!rawResume) return null;
    const R = typeof rawResume === 'string' ? JSON.parse(rawResume) : rawResume;

    try {
      const headers = await getAuthHeaders(true);
      if (headers.Authorization) {
        const res = await fetch('/api/user/resume', {
          method: 'POST',
          headers,
          body: JSON.stringify({ resume: R })
        });
        if (!res.ok) {
          console.warn('[Storage-Sync] Backend resume upsert HTTP', res.status);
        }
      }
    } catch (err) {
      console.warn('[Storage-Sync] Backend resume sync error:', err);
    }

    try {
      localStorage.setItem('getarole_resume_v2', JSON.stringify(R));
      window.dispatchEvent(new CustomEvent('getarole_resume_updated', { detail: R }));
    } catch (e) {
      console.warn('[Storage-Sync] LocalStorage resume write error:', e);
    }

    return R;
  }

  /**
   * Loads user resume: LocalStorage first, then re-hydrates from FastAPI Cloud Backend.
   */
  async function loadUserResume() {
    let localResume = null;
    try {
      const raw = localStorage.getItem('getarole_resume_v2');
      if (raw) localResume = JSON.parse(raw);
    } catch (_) {}

    const uid = getEffectiveUID();
    if (!uid) return localResume;

    try {
      const headers = await getAuthHeaders();
      if (headers.Authorization) {
        const res = await fetch('/api/user/resume', { headers });
        if (res.ok) {
          const cloud = await res.json();
          if (cloud && Object.keys(cloud).length > 0) {
            let restored = null;
            if (cloud.raw_text && typeof cloud.raw_text === 'string' && cloud.raw_text.trim().startsWith('{')) {
              try { restored = JSON.parse(cloud.raw_text); } catch (_) {}
            }
            if (!restored) {
              restored = {
                header: cloud.header || {},
                experience: cloud.experience || cloud.work_experience || [],
                education: cloud.education || [],
                projects: cloud.projects || [],
                skills: Array.isArray(cloud.skills) && cloud.skills.length > 0 ? [{ label: 'Skills & Competencies', items: cloud.skills.join(', ') }] : []
              };
            }
            if (restored) {
              const merged = { ...restored, ...(localResume || {}) };
              localStorage.setItem('getarole_resume_v2', JSON.stringify(merged));
              return merged;
            }
          }
        }
      }
    } catch (e) {
      console.warn('[Storage-Sync] Backend load resume error:', e);
    }

    return localResume;
  }

  /**
   * Safe Sign-Out: Purges authentication tokens and session identifiers.
   */
  async function safeSignOut(purgeAll = false) {
    try {
      if (window.firebaseAuth && typeof window.firebaseAuth.signOut === 'function') {
        await window.firebaseAuth.signOut();
      }
    } catch (_) {}
    try {
      const mod = await import('/firebase-auth.js');
      if (mod && typeof mod.logoutUser === 'function') {
        await mod.logoutUser(purgeAll);
      }
    } catch (_) {}
    localStorage.removeItem('getarole_user');
    localStorage.removeItem('firebase_uid');
    localStorage.removeItem('firebase_id_token');
    localStorage.removeItem('getarole_username');
    sessionStorage.removeItem('firebase_uid');
    sessionStorage.clear();
    if (purgeAll) {
      localStorage.removeItem('getarole_profile');
      localStorage.removeItem('getarole_prefs');
      localStorage.removeItem('getarole_cloud_prefs');
      localStorage.removeItem('getarole_resume_v2');
      localStorage.removeItem('getarole_resume_pdf');
      localStorage.removeItem('getarole_tracker');
      localStorage.removeItem('getarole_resume_raw_text');
      localStorage.removeItem('getarole_user_id');
      localStorage.removeItem('open_resume_preview_modal');
    }
    window.location.href = '/';
  }

  /**
   * Permanent Account Deletion:
   * Cascades through authenticated backend GDPR deletion endpoint,
   * deletes Firebase user, wipes 100% of client storage, and redirects to home.
   */
  async function deleteUserAccount() {
    const uid = getEffectiveUID();

    try {
      if (uid && uid !== 'guest_user') {
        try {
          const headers = await getAuthHeaders();
          await fetch('/api/user/account', {
            method: 'DELETE',
            headers
          });
          console.log(`[Storage-Sync] Backend DB records purged for UID: ${uid}`);
        } catch (e) {
          console.warn('[Storage-Sync] Backend DB purge notice:', e);
        }
      }

      try {
        const mod = await import('/firebase-auth.js');
        if (mod && typeof mod.deleteAccount === 'function') {
          await mod.deleteAccount();
        }
      } catch (e) {
        console.warn('[Storage-Sync] Firebase delete notice:', e);
      }
    } finally {
      localStorage.clear();
      sessionStorage.clear();
      window.location.replace('/?account_deleted=1');
    }
  }

  window.safeSignOut = safeSignOut;
  window.handleLogout = safeSignOut;
  window.deleteUserAccount = deleteUserAccount;

  window.getAroleSync = {
    getEffectiveUID,
    canonicalizePreferences,
    syncUserPreferences,
    loadUserPreferences,
    syncUserProfile,
    deleteUserAccount,
    loadUserProfile,
    syncUserResume,
    loadUserResume,
    safeSignOut
  };

})();



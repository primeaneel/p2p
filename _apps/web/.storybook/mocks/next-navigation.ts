export function useParams() {
  return { locale: "ru" };
}

export function usePathname() {
  return "/ru";
}

export function useRouter() {
  return {
    push: () => {},
    replace: () => {},
    prefetch: async () => {},
    back: () => {},
  };
}
